# Collector Source Expansion V0.2 Implementation Plan

**Goal:** Execute the user's A-G scope: bounded OpenAI/person discovery, versioned
public captures, explained cross-source deduplication, coverage and one manual pilot.

**Authority:** The 2026-10-12 user task; existing Research Intelligence Model V0.1,
Entity Monitoring V0.1, SourceDocument/DocumentVersion and Application/Tools boundaries.
No new domain design or UI contract. This is an additive collector implementation.

**Approach:** Pure small adapters feed the existing safe fetch and versioned document
repository. Existing Dossier append-only records hold operational observations and
event projections. The host application bridge queues review; it cannot verify or
promote a Signal/assertion. Discovery returns inactive source candidates, never subscriptions.

## Constraints And Rulings

- Preserve the already dirty feature checkout `codex/library-integration-v01`; no
  reset, stash, branch switch, worktree copying, merge, push or unrelated edits.
- No frontend/Figma, frozen DTO, database migration, timers, model or paid API calls.
- Pilot: OpenAI + four exact personal homepages; 90-day lookback ending 2026-10-12;
  at most 48 top-level HTTP attempts including robots; serial and byte/time bounded.
  Optional host-selected public DNS requests are separately disclosed, not called
  collector attempts. No automatic transport/identity/instance fallback.
- LinkedIn and Scholar: identity links only, no scraping. X remains access-restricted.
- Current employment is not inferred from publications or unknown end dates.
- Reuse existing person/entity/source IDs; unknown candidates have no new canonical ID.
- Initial discovery is `insufficient_history`, not an invented before/after transition.
  "Candidate Signal" means pending occurrence review; only a reviewed CandidateChange
  may become a verified Signal under the frozen contract.
- Ruling after storage/fixture inspection: all pilot people and OpenAI remain
  canonical identity candidates. A host-explicit candidate scope can record public
  observations/pending SignalView proposals without calling `track`, resolving the
  identity or enabling a subscription. The default bridge still requires resolved
  identities; candidate proposals carry `identity_pending`.
- Replays use verified saved payloads and original observation dates; no hidden network.
- API name search alone never resolves a person. ORCID or an exact homepage-owned work
  plus bibliographic authorship identifiers must corroborate an author mapping.
- One homepage-owned work only supports that work's byline linkage. Provider author
  clusters cannot propagate supported identity to unlisted papers; those remain
  per-paper candidates until independent identity evidence resolves them.
- Full text, metadata, profile identity, and discovery success are measured separately.

## Tasks

### 1. Pure adapters and identity evidence

- [x] Add failing tests for feed/category separation, dated changelog entries,
  GitHub releases/commits, bibliographic parsing and no name-only author matching.
- [x] Implement `source_expansion_adapters.py` and `person_source_discovery.py`.
- [x] Test own-profile vs coauthor links, stale affiliations, unsafe URLs, ORCID,
  exact paper identifiers, ambiguous authors, missing dates and untrusted HTML.

### 2. Versioned archive, deduplication and coverage

- [x] Add failing tests for multiple source versions per event, identity-key merging
  rather than titles, missing/blocked source reporting, budgets and idempotent replay.
- [x] Implement additive `source_expansion.py` using SourceDocumentRepository and
  Dossier journal. Cover first-observation review and exact prior-version comparison.
- [x] Add inactive OpenAI/person discovery inventory overlay. Do not edit active registry.

### 3. Host application bridge

- [x] Add failing tests for accepted version provenance, review proposals without
  canonical mutation, no forged/unknown refs and no new model-exposed write capability.
- [x] Implement the host-only bridge; reuse the existing application's journal,
  evidence/approval policy. Keep the network collector outside model dispatch.

### 4. CLI, small pilot and delivery

- [x] Add explicit manual CLI with isolated output, replay/resume, bounds and provider
  cost reporting. Parser fixtures and live results remain distinguishable.
- [x] Run one bounded dry run. Demonstrate or explicitly mark gaps for the five
  acceptance cases; no cached/synthetic substitute for a fresh result.
- [x] Run scoped/full available regression tests, compile/type/link checks, archive
  integrity and deterministic zero-network replay. Hash protected DB/DTO/UI/config.
- [x] Write coverage/adapters/identity/cost/gap report and update handoff/source index.

## Review Focus

- Shared site URLs or equal names must not merge identities; personal mentions must
  not turn into official organization statements or independent corroboration.
- Metadata-only JSON/XML responses must never appear as complete article text.
- Different releases/updates of the same model/work must not collapse from a token match.
- Byte/attempt gates, redirects and robots failures must remain visible, not empty success.
- New source candidates never enter an active queue, even when their homepage was readable.

## Execution Ledger

2026-10-12: Context read; V0.1 raw captures remain unchanged. Existing deterministic
AI capture is deliberately not repurposed as a network fetch. Implementation will
extend collectors locally and keep the application bridge host-only. No commits
are made without an explicit checkpoint request; tests and changed paths are the delivery.

2026-10-12 closeout: 36/48 top-level attempts, 21 usable captures, 9 blocked/failed
or unattempted sources, 65 inactive discoveries; 2 pending SignalViews, no canonical
writes. Four acceptance cases pass; recent-paper exact-person identity remains GAP.
Tau-bench is a historical per-work identity anchor; the provider-cluster-only
XMPIaaS result is explicitly candidate and excluded from supported projections.
Initial derived drafts/raw sources retained. Final output independently replayed
into an empty isolated archive, zero network, source receipt unchanged. 2,853 full
tests pass / 41 optional skips; 146 scoped tests, Python compilation, strict DTO
typecheck, 62 local links, hashes/provenance and SQLite integrity pass. Main UI,
frozen contracts, active registries and live database remain unchanged. No deployment,
scheduling, model/paid API calls, migration, merge, commit or push.
