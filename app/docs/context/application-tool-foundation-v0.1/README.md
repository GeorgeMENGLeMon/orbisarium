# Application Service + AI Tool Foundation V0.1

Prepared 2026-10-06; verification continued 2026-10-07. This is an opt-in local
foundation, not deployed production monitoring or a frontend AI chat. Architecture
and [ui-read.v0.1](../../contracts/ui-read-model-v0.1.ts) remain unchanged.

## What Is Implemented

```text
Existing SQLite / Dossier events / SourceDocument versions
                         |
                ResearchApplication
                  /             \
          FastAPI reads       ResearchTools
                                   |
                       one Agents SDK Research Agent
```

The service does not import OpenAI types. The SDK adapter imports application
operations; it cannot dispatch arbitrary Python methods, SQL, shell or files.
The old Workbench API/UI, database, collectors and timers remain untouched.

Fixture export checkpoint: **b2aff1a**, pushed to
`codex/workbench-learning-01`, not merged to main. The foundation implementation
is a separate change set. No new migrations or graph database.

## Application Interfaces

| Capability | Operations | Boundary |
|---|---|---|
| Identity/read | `find_entity`, `get_entity_snapshot` | Frozen Snapshot, not a second profile store |
| Search/graph | `search_library`, `get_local_neighborhood`, `get_relation`, `get_assertion` | Explain matches/edges; retain temporal state and exact revisions |
| Research/read | `get_signals`, `get_signal`, `list_research_questions`, `get_research_question`, `get_research_thread` | Grounded missing questions stay absent |
| Sources/evidence | `get_document_version`, `get_repository_document`, `get_evidence`, `resolve_source` | IDs and JSON pointers, never a caller-selected file path |
| Collection | `configure_source`, `capture_allowed_source`, `record_observation`, `compare_source_versions`, `list_candidate_changes` | Host-approved deterministic input only, two attempts, 200 KB per input; no web request |
| Analysis | `analysis_material`, `store_analysis`, `get_analysis` | Versioned **draft** in existing `analysis_artifacts`; not a quality-gated report |
| Proposal | `propose`, `get_proposal`, `list_proposals` | Fact/relation/question/source/connection proposals in Dossier events |
| Commit | `commit_proposal`, `verify_candidate_change` | Exact-content trusted-host approval; unavailable to model tool dispatch |
| Audit | `record_audit`, `get_audit` | Immutable application records, no model chain-of-thought |

Typed inputs/protocols are in `src/getinfo/application/contracts.py`. Read-model
JSON comes from the existing `ReadModels` adapter, not newly designed DTOs.

`prepare_export` is an explicit setup/import command. `connect` opens a prepared
store **read-only**, per request. A fixed fixture cutoff is distinct from capture
and publication dates; null import-recorded times use the replay cutoff, not the
machine's later wall clock. A production adapter/cutoff policy is not enabled.

## Read API

All paths below start with **`/api/v1/research/{dataset}`**, with explicit
`grounded` or `synthetic`. The router is opt-in through
`create_app(research_services=...)`; the existing default API/OpenAPI remains
unchanged. An enabled but unconfigured dataset returns 503, not demo fallback.

| Method | Path | Result |
|---|---|---|
| GET | `/entities?query=...` | Matching snapshots |
| GET | `/entities/{entity_id}/snapshot` | EntitySnapshot |
| GET | `/search?query=ReAct&intent=library` | SearchResponse |
| GET | `/entities/{entity_id}/neighborhood` | LocalNeighborhood |
| GET | `/signals?entity_id=...`, `/signals/{signal_id}` | SignalView list/detail |
| GET | `/questions?entity_id=...`, `/questions/{question_id}` | ResearchQuestionView list/detail |
| GET | `/threads/{thread_id}` | ResearchThreadView |
| GET | `/document-versions/{version_id}` | Exact exported version, omitted body remains null |
| GET | `/repository-documents/{document_id}` | Included repository section; no hidden local-file lookup |
| GET | `/evidence/{evidence_id}` | EvidenceReference |
| GET | `/relations/{relation_id}` | EntityRelationView |
| GET | `/assertions/{assertion_id}/revisions/{revision}` | AssertionView |

Responses preserve frozen DTO bodies. Headers carry `x-research-dataset`,
`x-read-contract` and the existing request ID. Invalid inputs return 400/422;
missing objects 404; unavailable stores 503. No POST/PUT/DELETE command routes.

Search intent remains **`library | graph_find | global`**. Matches/Related/
Mentioned in are result groups, not replacement intent enum values.

### Start Locally

Use the existing backend interpreter/environment, **not the SDK environment**:

```sh
PYTHONPATH=src python3 scripts/research_read_api.py \
  --prepare-bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --state-root output/research-read-api-local --port 18766
```

The command binds only `127.0.0.1`. Subsequent starts omit `--prepare-bundle`;
setup refuses an existing state directory. Stop the local server normally when
finished. It is never installed as a background service or scheduler.

## Tool Inventory And Permissions

**AUTO read:** `search_library`, `get_entity_snapshot`,
`get_local_neighborhood`, `get_signals`, `get_document_version`,
`get_repository_document`, `get_evidence`, `get_relation`,
`get_research_question`, `get_research_thread`, `list_research_questions`,
`get_analysis_material`, `list_candidate_changes`.

**AUTO analysis/proposal:** `store_analysis`, `propose_temporal_fact`,
`propose_relation`, `propose_research_question`, `propose_tracking_source`,
`propose_research_connection`.

**AUTO within collection limits:** `capture_allowed_source`,
`compare_source_versions` (comparison itself performs no capture).

**REQUIRES APPROVAL, not agent-exposed:** candidate verification, assertion/
relation promotion and saving a canonical question/thread. Identity merge/split
and destructive operations are **ALWAYS REQUIRES APPROVAL** and remain
unimplemented, not secretly available under a generic write tool.

`ResearchTools.inventory()` exposes schemas, permission, agent exposure and
canonical-mutation metadata. Pydantic rejects unknown input fields. Max 40 tool
calls and 12 SDK turns; execution is serial. Proposals must cite objects,
sources and evidence actually accessed during that run; existence alone is not
enough. Safe tools have no approval argument and cannot create approval grants.

`ApprovalAuthority` is a trusted host capability. Grants bind issuer, token,
reviewer, proposal ID, exact payload hash, operation and complete review payload,
and are consumed only after a successful transaction. Verification binds change,
evidence, reason, assertion revision and question/thread links and atomically
records its reviewer/receipt. A grant for question saving cannot authorize a
Signal review; the same proposal cannot commit again through another operation.
A model's `approved: true`, foreign grant or replay is not an approval.
Approval UI/runtime integration is future work.

Human-approved question commits create existing Dossier question/thread records.
Approved historical assertions retain validity intervals. Generic promotion
rejects model-supplied `currentBasis`; current monitoring revisions must use the
existing exact-version Signal/review path. Candidate factual proposals stay
factual; a research connection has explicit hypothesis/falsification semantics.
Candidate tracking sources are **not activated** automatically.
Actual assertion endpoints must appear in declared/accessed proposal scope;
both are identity-checked during promotion. Non-assertion proposals cannot carry
an assertion payload. Strict command-input validation rejects extra assertion
metadata without changing the frozen DTO. Review checks saved assertion semantics
(not just its ID/revision). Tool write results and staged audit extraction must
validate before their transaction commits, so a malformed result is not an
unreported successful write. Model-authored proposal/analysis output cannot
register new accessed objects, sources, evidence or canonical questions.

## SDK Runtime And Evidence Boundary

The spike uses one SDK `Agent`/`Runner`, actual `FunctionTool` callbacks and an
injected SDK `ScriptedModel`. Its next calls/answer are derived from returned
tool data; a changed test title changes the answer. The prescribed tool traversal
is test choreography, **not an LLM deciding what to investigate**.

**No API Key, CPA call, OpenAI provider request or SDK trace upload occurs.**
Application audit records run/workflow IDs, dataset, provider/model labels,
tool input/result/status, accessed objects/evidence/sources, proposals,
approval state, errors, latency and available usage. Scripted usage is not billed
provider usage. Model reasoning/chain-of-thought is never stored as domain data.

SDK 0.23.1 requires Starlette >=1.3.1, incompatible with this project's current
FastAPI constraint. Keep the spike in a **clean separate environment**, rather
than upgrading the backend or installing this requirement into its environment:

```sh
python3 -m venv output/research-agent-sdk-venv
output/research-agent-sdk-venv/bin/python -m pip install -r requirements-research-agent-spike.txt
PYTHONPATH=src output/research-agent-sdk-venv/bin/python scripts/research_agent_spike.py \
  --bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --output-root artifacts/runs/2026-10-07/research-agent-local
```

Use a fresh run directory. The base environment can run services/API/tests
without importing/installing Agents SDK. A live model must be explicitly injected
later, with credential approval, tool-call protocol preflight, reasoning effort,
token/cost limits, timeouts and privacy policy verified separately.

Official reference: [SDK deterministic testing](https://openai.github.io/openai-agents-python/testing/).

## Complete Offline Trace

Latest receipt: `artifacts/runs/2026-10-07/application-tool-foundation-offline-final/`.
It contains `agent-trace.json`, `read-models.json`, `validation.json` and the
isolated grounded database. These are ignored local run artifacts, not fixture
truth or files to upload automatically.

1. `search_library({"query":"ReAct"})`: **2 Matches / 2 Related / 2 Mentioned in**.
2. `get_entity_snapshot`: open the original paper Work returned by search.
3. `get_analysis_material`: inspect its bounded neighborhood and scoped relation.
4. `get_evidence`: retrieve `fixture_evidence_react_method`, primary-source only.
5. `list_research_questions`: **[]**; no grounded existing question is invented.
6. `store_analysis`: persist revision 1 with **draft** status and evidence/source refs.
7. `propose_research_question`: propose independent replication investigation,
   **pending_approval**, without modifying facts, questions, threads or Signals.

Eight model-boundary test calls, seven completed application tools; zero network
requests. Canonical state before/after is identical. Read API validation captured
seven actual response objects in a separate receipt and confirmed DB byte hashes
unchanged. Strict TypeScript checks use those actual objects, not declarations.
The final answer has a strict, complete output schema. It can cite only questions
actually returned by successful tools, not an ID guessed from another dataset or
looked up privately during output validation.

The read API also passed a real loopback HTTP smoke check: ReAct search and Work
snapshot returned 200 with dataset/contract/request headers. That temporary
server was stopped; no background service remains. The separate ASGI/typecheck
receipt is `artifacts/runs/2026-10-07/application-tool-foundation-read-api-final/`.

### Example Inputs / Outputs

```json
{
  "tool": "search_library",
  "input": {"query": "ReAct", "intent": "library", "limit": 20},
  "outputExcerpt": {
    "contractVersion": "ui-read.v0.1",
    "groups": {
      "matches": {"total": 2},
      "related": {"total": 2},
      "mentioned_in": {"total": 2}
    }
  }
}
```

The full output preserves matched field/reason, object type, navigation action,
snippet and provenance. It is not the excerpt above alone.

```json
{
  "proposalOutputExcerpt": {
    "kind": "research_question",
    "datasetClass": "grounded",
    "state": "pending_approval",
    "canonicalMutation": false,
    "evidenceIds": ["fixture_evidence_react_method"]
  }
}
```

The proposed question is independent replication of the returned paper title.
This is a new proposed inquiry, not a discovered existing question or verified
answer. The full draft includes answer criteria, next investigation and sources.

This is the actual proposed-question input (optional fields omitted):

```json
{
  "draft": {
    "text": "Which independent replications corroborate ReAct: Synergizing Reasoning and Acting in Language Models?",
    "objectRefs": [
      {"id": "fixture_work_arxiv_2210_03629", "kind": "work"},
      {"id": "fixture_concept_react", "kind": "concept"}
    ],
    "evidenceIds": ["fixture_evidence_react_method"],
    "sourceRefs": [{"record": "external_primary:arxiv:2210.03629v3", "path": "/title"}],
    "rationale": "The retrieved evidence is primary-source bounded, not an independent evaluation.",
    "answerCriteria": "Independent replication with version-bound results and limits.",
    "nextInvestigation": "Find independent replication sources before accepting an answer."
  }
}
```

Returned proposal ID: `proposal_eccf22accb5df1719a6469c8`;
draft analysis ID: `analysis_2fe40953d8a78cf72fe57434`. The pending proposal is
not returned as a canonical ResearchQuestion by read APIs until host approval.

## Verification Commands

```sh
python3 -m pytest tests/test_research_application.py tests/test_research_tools.py tests/api -q
output/research-agent-sdk-venv/bin/python -m pytest tests/test_research_agent_sdk.py -q
PYTHONPATH=src python3 scripts/validate_research_application.py \
  --bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --output-root artifacts/runs/2026-10-07/research-api-check
webui/node_modules/.bin/tsc --noEmit --strict --target ES2022 --module ESNext \
  --moduleResolution bundler artifacts/runs/2026-10-07/research-api-check/read-typecheck.ts
```

No visual QA is claimed: this task deliberately changes no frontend/Figma.

### Observed Results, 2026-10-07

| Check | Result |
|---|---|
| Complete backend suite, final code | **2684 passed, 40 skipped** in 246.01 seconds |
| New application/tools/read API subset | **32 passed** (included in the full suite) |
| Clean isolated SDK environment | **6 passed**; `pip check` found no broken requirements |
| Frozen fixtures | **13 original grounding + 67 model/export tests passed** |
| Strict TypeScript | Packet and seven actual read API response objects passed frozen-contract checks |
| Packet references | 329 provenance pointers, 185 object refs, 100 revision refs; zero unresolved |
| HTTP | Search/Snapshot returned 200 on loopback; temporary server stopped |
| Read-only API | Prepared store byte hashes unchanged after queries |
| Documentation | 22 relative file links in touched handoff/guide documents resolved |
| Review | Reproduced approval/provenance/atomicity/cutoff/schema defects fixed with regressions; final targeted re-review found no remaining issue |
| Protected files | Frozen DTO/fixtures/read slice/frontend unchanged; no migrations |

The base suite skips 14 optional PostgreSQL cases and 25 real HotpotQA-data
cases. Its one SDK-module skip is intentional; those **six SDK cases were run
separately**, not left unverified. No live-provider or production-crawl test is
claimed. Python compilation and `git diff --check` also passed.

Workbench DB SHA-256 before/after:
`c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`.
Packet SHA-256:
`ae71276697c6126e7cdf2e2e19ec650576dbc6e3e10382227d6429a55ccf0489`.
The foundation checkpoint contains the **21 intended repository files** listed
below on `codex/workbench-learning-01`, separate from the earlier portable fixture
checkpoint `b2aff1a`. Local databases, run receipts, SDK environments and caches
are excluded. This checkpoint adds no product or architecture changes and does
not enable a live provider, monitoring, or frontend integration.

## Remaining Before Real Monitoring

- Connect the approved frontend to read APIs, preserving Figma authority.
- Verify CPA/live model tool protocol, credentials, privacy and cost controls.
- Add authenticated human approval transport/UI, not a model approval tool.
- Replace deterministic capture inputs with a narrowly allowlisted real collector
  and measured timeout/redirect/size/SSRF/quality gates; keep schedules disabled.
- Pilot one real entity with observed evidence and explicit review; only then
  consider limited monitoring. Imported September Signals are not today's news.
- Keep fact freshness conservative; no unknown end date becomes confirmed-current.

## Exact Foundation Files

New:

- `src/getinfo/application/__init__.py`
- `src/getinfo/application/contracts.py`
- `src/getinfo/application/permissions.py`
- `src/getinfo/application/research.py`
- `src/getinfo/ai_tools/__init__.py`
- `src/getinfo/ai_tools/research.py`
- `src/getinfo/ai_tools/sdk_agent.py`
- `src/getinfo/api/routes/research.py`
- `scripts/research_agent_spike.py`
- `scripts/research_read_api.py`
- `scripts/validate_research_application.py`
- `requirements-research-agent-spike.txt`
- `tests/test_research_application.py`
- `tests/test_research_tools.py`
- `tests/test_research_agent_sdk.py`
- `tests/api/test_research_reads.py`
- `docs/superpowers/plans/2026-10-06-application-tool-foundation.md`
- `docs/context/application-tool-foundation-v0.1/README.md`

Modified:

- `src/getinfo/api/app.py` (opt-in service factory/router only)
- `docs/context/getinformation-chat-handoff.md`
- `docs/context/getinformation-source-index.md`

Excluded: local SDK environments, test caches, SQLite databases, run receipts,
provider credentials and full private article bodies. Original frozen contracts,
fixture JSONs and Workbench DB remain unchanged.
