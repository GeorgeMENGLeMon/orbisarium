# Entity Monitoring V0.1

Status: frozen monitoring contract; no monitors/timers/collectors enabled.
Prepared: 2026-10-05; final amendment: 2026-10-06. Depends on [Research Intelligence Model](research-intelligence-model-v0.1.md). Production implementation is not authorized.

## Subscription and Operations

A tracking subscription references a resolved object, permitted channels, why to observe, optional question/thread references, priority and a bounded budget. Discovery, manual directory review and a successful HTTP request do not activate it. A source can serve several targets; capture once and fan out observations with their roles.

Reuse source registration, identity evidence, capture receipts, V2 document versions, source health, deduplication and [CapturePolicy](../../src/getinfo/sources/capture_policy.py). Existing interval defaults are implementation history, not an approved budget or proof that tracking currently runs.

Identity sources include homepage/institutional page, verified external identifiers and source profile links. Dynamic sources may include Blog/Research, X, paper metadata, GitHub, talks and external coverage. Their roles differ: an institutional identity page can support affiliation; an interview can reveal a stated interest; an external article may only mention the person. Preserve those roles.

Scholar/X restrictions remain explicit; use permitted public alternatives or local authorized browsing when available. Missing credentials/challenges are operational blocks, not evidence of inactivity. Public replication must preserve the private/public boundary of existing source policy.

## Minimal State Transition

The frozen domain path is **CaptureResult → Observation → CandidateChange → verified Signal → optional AssertionRevision**. A source-page change must never directly mutate a domain fact. Failed capture stops before a usable Observation; unchanged content stops before CandidateChange; unresolved/rejected candidates stop before verified Signal. Even a supported CandidateChange cannot revise a fact without the verified, target-bound Signal and an explicit revision decision.

```mermaid
flowchart LR
  A[Allowed capture attempt] --> B{Transport and content quality}
  B -->|failure / login wall / blank| F[Failed CaptureResult]
  B -->|usable| CR[Successful CaptureResult]
  CR --> V[Observation: versioned source]
  V --> D{Compare with prior usable observation}
  D -->|unchanged or cosmetic| N[No domain change]
  D -->|meaningful difference| C[CandidateChange]
  C --> R{Identity / time / source / evidence checks}
  R -->|insufficient / conflicting| U[Unresolved or disputed observation]
  R -->|rejected| X[Rejected candidate with reason]
  R -->|supported for stated scope| S[verified Signal]
  S --> P{Changes a factual assertion?}
  P -->|yes| T[optional AssertionRevision]
  P -->|no| I[Interpretation / research association]
```

These are related records, not one mutable `status` field. A capture receipt has attempt state; an Observation references its source version; a CandidateChange compares observations; a Signal describes a supported occurrence; an Assertion revision preserves old factual knowledge. Each transition references its inputs and decision. A hypothesis can be proposed from an unresolved observation without promoting it.

## Change Meanings and Gates

| Candidate type | Required check before a verified signal | What must not be inferred |
|---|---|---|
| publication_added | Resolve Work and source metadata; distinguish new publication from discovering an old one; preserve original publication date | First capture equals today's publication |
| repository_created | Verify repository identity and creation metadata; distinguish transfer/rename/import | A new URL means a new project or authorship |
| project_announced / work_released | Preserve announcement/release scope, authoring source and known occurrence time | Announcement proves implementation quality or results |
| affiliation_changed / role_changed | Correct person/org resolution; comparable before/after facts, source role, time precision and contradictions | Name disappears from homepage => left organization |
| channel_changed | Resolve channel owner; compare supported old/new bindings | Redirect or temporary outage means identity change |
| possible_research_direction_shift | Several relevant works/statements over a declared window, counterexamples and alternative explanations | One post proves a permanent direction shift |

Direction shift stays an interpretation/research hypothesis unless the narrower claim is a sourced statement such as "the lab announced a program". In that case the announcement can be verified while the inferred strategic change remains separate.

## Idempotency and Bounded Work

Deduplicate observations by logical document/version and receipt; candidate changes by comparison pair, target and change meaning; signals by resolved occurrence/work, not by every mention URL. Preserve distinct source observations and their publication times. A retry can update operational progress without generating a second announcement or silently replacing the original evidence.

Attempt/time/byte/domain budgets, serial bounded queues, conditional requests where supported, backoff and per-channel permitted capture methods constrain monitoring. A source failure cannot expire a factual affiliation. Historical/identity reconciliation can run less often than new-post discovery. This pass freezes the boundary; budgets/cadences require a later explicit operational decision.

Record interruptions/retries in operations. An interrupted task is not a negative observation. If prior snapshots are missing, emit `insufficient_history`, not a fabricated before/after transition. Raw HTML differences can be navigation, rendering or timestamp changes; compare extracted semantic content and source metadata before proposing domain change.

## Read Boundary and Verification

Operational status is available to a health view, while domain views consume `SignalView`, `TemporalFactView` and evidence references. A normal profile may report the last usable observation and coverage gap. A capture-success badge must not stand in for verified identity or a confirmed career change.

The offline synthetic fixture includes a changed homepage with an unresolved candidate affiliation and an unassigned signal. These are fictional contract cases, not live monitoring receipts. No production queue, database schema, cloud resource or scheduled task changed in this pass.
