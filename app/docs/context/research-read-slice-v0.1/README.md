# Research Read Slice V0.1

Date: 2026-10-06. Scope: **one executable, offline backend slice**, approved after the Architecture Freeze. No frontend/Figma work, production API, crawler, model call, scheduler or graph database.

This is not a second production intelligence system. It proves that the frozen [read contract](../../contracts/ui-read-model-v0.1.md) can be derived through commands, storage and queries rather than only serialized by a fixture builder. Grounded metadata and fictional state transitions remain in different databases and exports.

## What Runs

```text
Explicit fictional TrackedEntity
  -> CaptureResult (success or failure)
  -> Observation (exact original version and content hash)
  -> CandidateChange (unresolved; source text changed)
  -> explicit, source-version-bound review
  -> supported Signal (question/thread links optional)
  -> optional approved assertion revision
  -> EntitySnapshot / relations / question / thread projections
  -> grouped SearchResponse and bounded LocalNeighborhood
```

Capture, comparison and even verified Signal creation do **not** modify facts. A fact revision requires a separate command, a reviewed Signal and an explicitly approved assertion ID/revision. The old statement and its original evidence remain intact. Here, a reviewer approves a fictional appointment; no real person's employment is changed.

The real-data demonstration imports the existing frozen ReAct metadata and source-backed directory/repository inputs. It does not refetch a paper, manufacture an author affiliation, or label an old document as today's news. Search derives name/alias results and uses explicit source-bearing associations/mention entries as its small local index. It is not embedding search or complete corpus search.

## Storage and Contract Map

| Output / operation | Implementation | Existing storage reused |
|---|---|---|
| Generic assertions / temporal facts | [assertions.py](../../../src/getinfo/research_slice/assertions.py), [service.py](../../../src/getinfo/research_slice/service.py) | Immutable JSON records in `dossier_events`; legacy `ProfileClaim` read adapter keeps unresolved strings and date precision |
| Tracking and monitoring receipts | `SliceService.track`, `capture`, `compare`, `verify_change`, `revise_assertion` | Scoped Dossier journal; original versions, content-addressed objects, clean anchors through `SourceDocumentRepository` |
| EntitySnapshot / EntityRelationView / SignalView | [read.py](../../../src/getinfo/research_slice/read.py) | Existing canonical identity IDs plus immutable journal records; Work/Concept snapshots are not new SQL entity classes |
| ResearchQuestionView / ResearchThreadView | Question revision, reframe and candidate-answer commands; read projections | Actual `research_dossiers`, `dossier_questions`, `dossier_claims`, `dossier_evidence`; version-specific and cross-thread references in events |
| SearchResponse | Separate Matches / Related / Mentioned in queries | Imported canonical labels and source-backed index entries; results explain field, reason, provenance and navigation intent |
| LocalNeighborhood | One-hop default, bounded expansion up to three hops | Assertion/endpoint joins in Python; group memberships computed per request, never stored as ontology classes |

**Migrations: none added.** The runner initializes isolated SQLite files with the existing migration runner. It never opens the regular Workbench database. The infrastructure journal is not a research thread that owns every fact; it is a temporary persistence adapter to test immutable semantics. Production storage/indexing and review permissions remain separate future decisions.

## Run and Inspect

From the repository root:

```sh
python3 scripts/research_read_slice.py
```

The runner prints a new directory under `artifacts/runs/<date>/research-read-slice-<id>/`. `--run-root` may specify another **new or empty** directory. It refuses to overwrite a previous run. No API key or frontend server is required.

| File | Meaning |
|---|---|
| `grounded/data/slice.sqlite`, `grounded/objects/` | Grounded, source-backed input only; no fictional monitoring records |
| `synthetic/data/slice.sqlite`, `synthetic/objects/` | Explicit fictional research and monitoring case, persisted separately |
| `grounded-read-models.json` | All requested read projections, source records and ReAct query results |
| `demo-read-models.json` | All requested projections plus actual local monitoring receipts; `datasetClass=synthetic` |
| `before-snapshot.demo.json` | Snapshot before source review and assertion promotion |
| `read-models.typecheck.ts` | Literal exports checked against the existing TypeScript DTOs |
| `receipt.json` | Counts, provenance checks, boundaries and output names; not a production acceptance receipt |

Generated databases and run files are ignored by Git; no credentials, database dumps or full run capsules belong in the commit. Existing frozen fixture files are unchanged and remain the deterministic inputs. The runner's local receipts are not retrospective production collection receipts.

## Representative JSON

These are **excerpts**, not complete DTOs. Full responses include their provenance, nullable fields, limitations and declared query policies. The real ReAct search must not be concatenated with the fictional profile/question responses into an unlabeled dataset.

### EntitySnapshot: Fictional

```json
{
  "ref": {"id": "fixture_person_a", "kind": "person"},
  "displayName": "Example Researcher A",
  "tracking": "active",
  "freshness": "recent_observation",
  "currentFactRefs": [{"id": "fixture_affiliation_b", "revision": 2}],
  "historyAvailable": true,
  "origin": "synthetic_contract_case"
}
```

The complete output has an explicit timestamp cutoff. Eligibility needs resolved identities, a supported factual revision, revision-scoped supporting evidence, valid temporal applicability and explicit current-source wording. Unknown `validTo` alone is never enough. This prototype uses a **30-day observation freshness limit**, not a universal employment-fact policy.

### SearchResponse: Grounded

```json
{
  "query": "ReAct",
  "groups": {
    "matches": {"items": [{"object": {"id": "fixture_concept_react", "kind": "concept"}, "matchReason": "Exact canonical name", "matchedField": "displayName", "rankTier": 0}]},
    "related": {"total": 2},
    "mentioned_in": {"total": 2}
  }
}
```

Matches include the exact method name and the paper-title prefix. Related entries explain the directory/reading-guide association; they do not establish author identity. Mentioned in returns two repository documents with source snippets, not newly captured news. Graph Find excludes document-body mentions and uses recenter actions.

### LocalNeighborhood: Fictional

```json
{
  "center": {"id": "fixture_person_a", "kind": "person"},
  "query": {"includeHistory": false, "includeHypotheses": false},
  "nodes": [{
    "object": {"id": "fixture_team_b", "kind": "team"},
    "primaryGroup": "context",
    "inclusionReason": "Included by declared relation and query policy; inspect each relation context",
    "relationContext": [{
      "relationId": "relation_fixture_affiliation_b_r2",
      "assertion": {"id": "fixture_affiliation_b", "revision": 2},
      "epistemicCategory": "factual",
      "verification": {"state": "supported"},
      "temporalStatus": "current"
    }]
  }]
}
```

Core / Network / Context / History are response memberships. An object can have several memberships. A sparse or empty group is correct when no qualifying relation exists. The selected center has a selection reason, not invented evidence. Every actual relation context includes its exact evidence IDs and full verification basis. Historical and unknown applicability are never relabeled current by requesting history.

### ResearchQuestionView: Fictional

```json
{
  "id": "fixture_question_a",
  "currentRevision": 2,
  "revisionIds": ["fixture_question_a@1", "fixture_question_a@2"],
  "status": "investigating",
  "threadIds": ["fixture_thread_a", "fixture_thread_b"],
  "candidateAnswerRefs": [{"id": "fixture_answer_a", "revision": 1}],
  "relevantEvidence": [{"evidenceId": "fixture_evidence_support", "purpose": "motivated_question"}]
}
```

The candidate answer references question revision 2 and has supporting/contradicting evidence. Question-level evidence is motivation/background, not proof of the question. An unresolved transfer hypothesis stays a hypothesis. The different-workload inquiry has its own `fixture_question_reframed` ID and a reframe link. Both threads span a person, Lab, work and concept. No answer or real research outcome is declared resolved.

## Checks and Remaining Limits

Run the focused suite and original fixture checks:

```sh
python3 -m pytest tests/test_research_read_slice.py -q
python3 -m unittest discover -s docs/context/ui-grounded-fixtures/model-v0.1 -p 'test_*.py' -v
python3 -m unittest discover -s docs/context/ui-grounded-fixtures -p 'test_*.py' -v
webui/node_modules/.bin/tsc --noEmit --strict --target ES2022 --module ESNext --moduleResolution bundler <run-root>/read-models.typecheck.ts
```

Coverage includes the seven requested boundaries, wrong-version evidence, immutable/replayed commands, explicit review scope, rejected input, capture ordering, stale observation, question identity/reframing, cross-thread links and persistence after reopening. Validation counts and final execution details belong in the run receipt/delivery report rather than being inferred from these instructions.

Observed final validation on 2026-10-06: **153 backend tests passed**, including 36 slice tests; two optional PostgreSQL tests skipped because no test database URL was configured. The original fixture suites passed **39 + 13** tests. All generated DTO literals passed strict TypeScript checks; Python compilation and 30 internal file links across the five updated/new Markdown guides passed. The independent review's five findings have regression coverage and were rechecked. The existing Workbench database SHA-256 stayed `c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`.

The final local run is `artifacts/runs/2026-10-06/research-read-slice-v01-final/` (ignored, not a GitHub fixture directory). Its source-pointer checks passed for **323 grounded + 96 synthetic** references. It recorded two captures, two observations, one candidate, one review and one assertion revision. ReAct search returned **2 Matches / 2 Related / 2 Mentioned in**. This is evidence of the local slice only, not a production rollout.

Limitations: isolated opt-in journal scans rather than production indexes; a tiny imported search index; explicit reviewer decisions rather than automated semantic verification; prototype freshness policy; no support for converting unknown legacy string affiliations into resolved organization IDs. `criteria_clarification=True` is an explicit reviewer declaration for tightening an unchanged inquiry, not automated equivalence detection. The runner does not wire these models into existing APIs, WebUI or Figma. Stop here before that next implementation phase.
