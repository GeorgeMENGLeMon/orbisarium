# Architecture Freeze / Contract Fixtures V0.1

Prepared: **2026-10-05**; final amendments and validation: **2026-10-06**. Status: frozen architecture/contract artifacts, authorized for commit/push on the existing branch. Production implementation is not authorized. No schema, migrations, runtime APIs, UI or Figma files changed.

## Read in This Order

For frontend/Make consumption after contract acceptance, use the
[portable UI export and coverage guide](design-handoff/README.md). Its single
packet includes all view-required resources in separate grounded/fictional
namespaces; the frozen files below are unchanged historical inputs.

1. [Research Intelligence Model](../../../architecture/research-intelligence-model-v0.1.md): two peer axes, temporal assertions, relation dimensions, questions/threads, explicit decisions and unresolved persistence choices.
2. [UI Read Model](../../../contracts/ui-read-model-v0.1.md) and [TypeScript contract](../../../contracts/ui-read-model-v0.1.ts): versioned read boundary, not deployed endpoints or tables.
3. [Search semantics](../../../architecture/search-semantics-v0.1.md): Matches / Related / Mentioned in and Graph Find intent.
4. [Monitoring semantics](../../../architecture/entity-monitoring-v0.1.md): operational capture is not a factual change.
5. [Grounded bundle](grounded.json), then the separately labeled [fictional contract cases](synthetic.json).

The [previous grounding report](../README.md), field map, missing-data report, density audit and Reader companion remain applicable. This directory adds new semantics/examples **alongside** that export; it does not retime, replace or relabel the old snapshot as newly collected research.

## What Is Real and What Is Not

| Bundle | Contents | Evidence boundary |
|---|---|---|
| `grounded.json` | 39 readable objects: 10 directory entities, 10 concepts, 17 recommended/sourced works and 2 repository documents; 22 historical reading signals; 31 catalogue assertions plus 1 sourced factual assertion | Uses the inspected 2026-10-04 export and two repository sections. The ReAct paper metadata/abstract was additionally checked on 2026-10-05. No runtime import was made. |
| `synthetic.json` | 6 fictional objects; 7 assertion revisions including past/current/parallel appointment, corrected historical boundary, withdrawn candidate affiliation and unresolved transfer hypothesis; 2 questions with 3 revisions; 2 cross-object threads; 1 unassigned signal; fictional monitoring case | Only tests contract states. Fictional evidence/verification is not a real affiliation, measured result, persisted question or capture receipt. |

All new sourced ReAct IDs and all fictional IDs use `fixture_`; they do not assert a new production canonical identity. Original directory, reading-event, Work/Concept projection and source-document/version IDs are retained where applicable. Literal paper author names are **not** automatically resolved to registry people.

Local runtime gaps remain: zero profile claims, factual entity edges, research questions/threads, evidence spans and annotations in the inspected snapshot. Its 110 reading entries are historical, not an active daily collection. The added external ReAct evidence is an offline primary-source reference, **not** a row in the empty runtime evidence table. The copied `provenanceRecords` include dependencies used by the original audit, not additional tracked profiles.

## Required Cases

| Case | Exact example | Limit |
|---|---|---|
| Rich person | `atlas_person_tri_dao` | Rich directory: 4 channels / 2 directions / 3 recommended resources. Not a career biography. |
| Medium person | `atlas_researcher_percy_liang` | Existing rationale/topic/identity entry, no works or career filler. |
| Sparse person | `person_lilian_weng` | Name + X, unknown role, no portrait, no inferred tracking. |
| Historical affiliation | `fixture_person_a`, fictional bundle | Old assertion and corrected revision retained; new appointment and parallel advisory role are separate assertions. Year precision preserved. |
| Lab/team | `atlas_uni_eth_spcl` (research_group), plus fictional `fixture_team_b` | Parent university is not silently substituted for its team; real members are not populated. |
| Work / Concept | `fixture_work_arxiv_2210_03629` / `fixture_concept_react` | Source-bound `describes_method`, not benchmark replication or imported author identity. |
| Factual / semantic | ReAct describes method / catalogue topic and recommended-reading associations | Different categories with separate verification states and bounded basis. |
| Candidate factual / hypothesis | `fixture_candidate_affiliation@1` / `fixture_hypothesis_transfer@1` | Candidate affiliation stays factual; transfer hypothesis remains unresolved and includes falsification conditions. |
| Unresolved question | `fixture_question_a`, revision 2 | Disputed candidate answer; evidence supports/contradicts the answer, not the question. |
| Revision / reframe | `fixture_question_a@1`, `@2`; `fixture_question_reframed@1` | Clarifying a metric retains identity; new application gets a new linked question. |
| Multi-entity thread | `fixture_thread_a`, `fixture_thread_b` | Both involve person/lab/work/concept; one question belongs to both by reference. No child-of-person ownership. |
| Optional tracking / unassigned signal | Fictional B remains untracked; `fixture_signal_unassigned` has no thread/question | A thread link does not activate tracking; signals need not wait for questions. |
| Monitoring | `fixture_monitoring_homepage` | Success + changed observations + unresolved candidate; no verified signal or assertion revision. |
| Same-name identities | Unavailable in grounded data | Preserve Hao Zhang's caution; do not create a second real namesake. |

## Neighborhood and Density Cases

| Query | Nodes / relations | Mode and expected meaning |
|---|---:|---|
| `graph-strict-default` | 1 / 0 | Only selected Tri Dao identity. Candidate neighbors excluded; a sparse response is correct. |
| `graph-small-catalogue` | 6 / 5 | Explicit candidate-directory browsing, one hop. All edges are catalogue associations. |
| `graph-medium-catalogue` | 15 / 14 | Explicit candidate browsing **and** two-hop expansion; truncated bounded sample, not default query. |
| `fictional-history-requested` | 3 / 3 | Past/current/parallel appointments; overlapping History/Context query memberships. Superseded revision is not duplicated as a current edge. |
| `fictional-hypothesis-requested` | 2 / 1 | Explicit inclusion of an unresolved hypothesis. No inferred factual promotion. |

Core/Network/Context/History are query memberships, not saved entity classes, confidence tiers or required rings. No visual coordinates, radius or Approved Figma dimensions are changed here. Real directory identities still have stored status `candidate`; `deep_reviewed` directory status does not resolve them automatically.

Final amendments preserve snapshot/fact `asOf` and explicit freshness; add
revision actions and reasons without deleting history; gate every monitoring
promotion through a verified Signal; require human-readable search match reasons;
and expose each node's incident relation/evidence/verification/temporal contexts.
The fictional history graph deliberately includes both historical and current
connections to the same Lab. A withdrawn assertion is not a refuted world fact.

Preserve the [full prior density audit](../density-and-edge-cases.md): entity names up to 48 characters, source labels up to 71, event titles up to 202, no exact duplicate names, 5 shared-URL groups, maximum catalogue direct degree 5. The new ReAct title is 58 characters; selected recommended Work labels reach 71. URL-like titles remain URL-like. Relation labels remain as long as 36 characters; hypothetical/history qualifiers should be tested without rewriting factual values to fit.

Reader cases remain in the original export: 249-character short document; 50,745-character long document; 216-character wrong-extraction example. Shared bodies remain omitted for rights review; the full local-only companion is still under ignored `output/ui-data-grounding/reader-bodies.local.json`. This pass does not upload it or invent a successful real annotation/evidence state. ReAct evidence only exercises metadata-source inspection, not a version-bound Reader annotation.

## ReAct Search: Exact Fixture

`search-react` supplies three groups, each with two results:

- Matches: ReAct method (exact name); original paper (prefix title match, not falsely labeled exact full title).
- Related: Shunyu Yao (stored watch rationale explicitly mentions ReAct); agents (repository guide association). Neither result creates authorship or collaboration edges.
- Mentioned in: `docs/research/sources.md#react` and the CoALA/ReAct section of `docs/research/topics/research-agents.md`. These are repository-text hits, not fresh posts or runtime source documents.

`search-react-graph-find` returns only the method/work candidates with recenter actions. It has no body results. Every result carries type, group, matched field/kind, rank tier, reason, provenance and navigation intent.

The inspected primary source is [ReAct on arXiv](https://arxiv.org/abs/2210.03629), version 3. Bibliographic dates remain 2022-10-06 (submitted) and 2023-03-10 (revised), not this pass's check date. Source text is bounded to a four-word quote; no full paper is redistributed.

The exact-case local mention check covered the **22 bodies in the prior exported Reader companion**, not all 110 runtime bodies, all backups or the web. No hit was found in that bounded scope. Do not fabricate a captured ReAct signal to fill Mentioned in.

## Reproduce Offline

From the repository root:

```sh
python3 docs/context/ui-grounded-fixtures/model-v0.1/build_fixtures.py
python3 docs/context/ui-grounded-fixtures/model-v0.1/validate_fixtures.py \
  --receipt docs/context/ui-grounded-fixtures/model-v0.1/validation.json \
  --validated-on 2026-10-06 \
  --emit-typecheck output/architecture-freeze/fixture-typecheck.ts
python3 -m unittest discover \
  -s docs/context/ui-grounded-fixtures/model-v0.1 -p 'test_*.py' -v
webui/node_modules/.bin/tsc --noEmit --strict --target ES2022 \
  --module ESNext --moduleResolution bundler \
  output/architecture-freeze/fixture-typecheck.ts
```

The builder reads the existing JSON and two Markdown sections; it opens no runtime database and makes no network/model calls. The primary-source metadata is a bounded reviewed input, not fetched again on regeneration. Repository section drift requires intentional review/regeneration.

The [receipt](validation.json) records source-pointer, object-reference, assertion/revision, relation-dimension, evidence-use, question/thread, grouped-search and neighborhood checks. TypeScript checks literal JSON against the recommended DTOs, not merely the DTO syntax. Unit checks include negative mutations so an invented name, invalid timestamp, fake promotion, missing source, question-support target or Graph Find body leak is rejected.

These are offline contract checks, **not** shipped query performance, fresh collection, deployed feature acceptance or Make visual QA. No application-wide tests/build are claimed.

Verified in this pass: **39 contract tests + 13 original grounding tests**
passed; **453 grounded + 78 fictional source-pointer checks** passed; both JSON
bundles passed strict TypeScript literal checks; **105 internal links** across 15
artifact/entry documents resolved; original export validation still passed
459 references and 3 local-body checks. The runtime database file SHA-256 was
identical before/after these offline checks. No API/service or application-wide
test suite was run for this documentation-only pass.

## Review Before Implementation

The semantic decisions to approve are the two peer axes, generic assertion/read adapter rather than overloaded ProfileClaim, independent relation dimensions, revision/reframe rules and sparse default neighborhood/search intent.

Still to choose before runtime work: assertion-revision persistence, tracking-settings store and budget/freshness/review policy, cross-Dossier question membership and legacy adapter order. These are explicitly unresolved, not concealed migrations.

The final user-authorized action is artifact commit/push on the existing branch.
This pass does not start migrations, merge into main, monitoring, model analysis,
frontend redesign or a production implementation phase.

## Exact Files in This Pass

New architecture/contract files:

- [docs/architecture/research-intelligence-model-v0.1.md](../../../architecture/research-intelligence-model-v0.1.md)
- [docs/architecture/search-semantics-v0.1.md](../../../architecture/search-semantics-v0.1.md)
- [docs/architecture/entity-monitoring-v0.1.md](../../../architecture/entity-monitoring-v0.1.md)
- [docs/contracts/ui-read-model-v0.1.md](../../../contracts/ui-read-model-v0.1.md)
- [docs/contracts/ui-read-model-v0.1.ts](../../../contracts/ui-read-model-v0.1.ts)

New files under `docs/context/ui-grounded-fixtures/model-v0.1/`:

- [README.md](README.md)
- [grounded.json](grounded.json)
- [synthetic.json](synthetic.json)
- [build_fixtures.py](build_fixtures.py)
- [validate_fixtures.py](validate_fixtures.py)
- [test_validation.py](test_validation.py)
- [validation.json](validation.json)

Existing files updated for navigation/checkpoint continuity:

- [docs/context/README.md](../../README.md)
- [docs/context/getinformation-chat-handoff.md](../../getinformation-chat-handoff.md)
- [docs/context/getinformation-source-index.md](../../getinformation-source-index.md)
- [docs/context/ui-grounded-fixtures/README.md](../README.md)
- [docs/architecture/ui-backend-contract-v0.2.md](../../../architecture/ui-backend-contract-v0.2.md)

The original grounding directory was already uncommitted; it was preserved and
is included as the dependent audit snapshot in the authorized artifact commit.
The generated TypeScript literal
check is local/ignored at `output/architecture-freeze/fixture-typecheck.ts` and is
not a runtime frontend implementation. Ignored Python bytecode is not delivery.
