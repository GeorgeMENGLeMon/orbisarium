# Context Allocation and Portable Runtime

Date: 2026-06-11

## Summary

GetInformation should treat context as a managed runtime resource, not as a large prompt blob.

The right target is:

```text
shared evidence registry
-> context allocator
-> task-specific context packs
-> bounded subagent workflows
-> worker notes / compaction
-> critic synthesis
-> analysis artifact
```

The system should also be portable across macOS, Linux VPS, Azure, DigitalOcean, Google Cloud, and any normal PC.
macOS-only collection is allowed only as an optional private-source adapter, not as a core runtime assumption.

## Research Basis

Current agent engineering guidance converges on a few principles:

- Context is finite and noisy. More context is not automatically better.
- The best context is the smallest high-signal subset needed for the current decision.
- Long-horizon tasks need compaction, structured notes, and multi-agent decomposition.
- Subagents are useful mostly because they isolate search/read noise from the parent context.
- Server-owned orchestration is appropriate when the application owns state, tools, approvals, and storage.
- Skills / AGENTS.md / runbooks should be repo-local and progressively loaded.

For GetInformation, this means subagents should not receive the full topic universe.
They should receive a purpose-built context pack, a context budget, and references they can expand when needed.

## Current State In Repo

Already implemented:

- `AgentSharedContext` with `context_id`, evidence ids, topic, documents, rubric, worker registry, and workflow policy.
- Semantic critic / orchestrator that can return workflow plans.
- Phase-parallel worker dispatch.
- Bounded child workflows through `child_workflow_request` and `proposed_child_tasks`.
- Task-specific `Context Pack` allocation and worker `context_receipt` validation.
- Runtime profiles for `local_dev`, `vps_public`, `vps_full`, and `portable_pc`.
- Portable bootstrap that creates runtime directories and a non-secret env file.
- JSONL traces for quality loop, shared context, workflow, review, and dispatch.
- Runtime config through `.env`, `config/research-agents.yaml`, `contracts/*.yaml`, and `systemd/`.
- VPS deployment docs, Azure checklist, systemd units, Docker Postgres option, and read-only WebUI.

Remaining gaps:

- Persistent DB table for context packs is not required yet; packs are artifact-backed.
- macOS-only browser helper scripts still exist as optional local adapters and should be kept out of `vps_public`.
- `export_runtime_bundle.py` / `import_runtime_bundle.py` are implemented for artifact/config/report bundles.
- Full systemd install automation remains future work.

## Proposed Context Model

### 1. Context Registry

The registry is the global source of references for a run.
It should store references, not blindly inline text.

Objects:

```text
source_documents
document_chunks
raw_events
normalized_events
signal_events
research_topics
topic_timeline
people / person_edges
publications / paper_lineage
research_hypotheses
experiment_blueprints
analysis_artifacts
worker_notes
context_packs
```

Every object should have:

```text
id
type
uri / db ref
title
source_url
trust_tier
privacy_scope
token_estimate
summary
created_at / observed_at
```

### 2. Context Pack

A context pack is the actual payload sent to a subagent.
It is not the full database.

Schema:

```json
{
  "context_pack_id": "ctxpack_...",
  "context_id": "ctx_...",
  "task_id": "task_...",
  "worker_agent_id": "paper_research_agent",
  "objective": "Map paper lineage and missing experiments.",
  "budget": {
    "max_input_tokens": 24000,
    "max_output_tokens": 4000,
    "max_expand_calls": 4
  },
  "invariants": {
    "topic": {},
    "non_goals": [],
    "allowed_scope": [],
    "privacy_rules": []
  },
  "evidence_refs": [],
  "included_chunks": [],
  "compressed_prior_notes": [],
  "omitted_high_value_refs": [],
  "required_output_fields": [],
  "context_receipt_required": true
}
```

### 3. Context Pack Types

Different subagents need different context shapes:

| Pack Type | Used By | Context Strategy |
| --- | --- | --- |
| `source_coverage_pack` | source coverage worker | source map, missing source families, top refs only |
| `paper_lineage_pack` | paper research worker | abstracts, paper metadata, author/lab graph, citations |
| `deep_read_pack` | article/paper explanation worker | original chunks in order, source URL, summary, glossary |
| `experiment_design_pack` | experiment designer | mechanism summary, related methods, available code/data, constraints |
| `people_graph_pack` | graph worker | person cards, affiliations, edges, unresolved aliases |
| `market_policy_pack` | finance worker | market events, company links, macro/policy refs |
| `expert_lens_pack` | expert lens worker | selected expert corpus chunks + source chunks + lens rubric |
| `synthesis_pack` | final synthesizer | distilled worker outputs, contradictions, evidence receipts |

### 4. Allocation Algorithm

The allocator should score candidate context items by:

```text
final_context_score =
  task_relevance
  + evidence_trust
  + recency_or_lineage_need
  + graph_centrality
  + novelty
  + required_by_rubric
  - redundancy_penalty
  - privacy_risk_penalty
  - token_cost_penalty
```

The goal is not to maximize included text.
The goal is to maximize expected usefulness per token.

### 5. Context Lease, Not Context Dump

Workers should receive:

- a compact context pack
- stable evidence ids
- chunk excerpts
- expansion budget
- instructions for how to request more context

They should not receive:

- every raw source payload
- unrelated topic history
- full private documents unless the task explicitly needs them
- previous worker scratch text unless already compacted

This is a `context lease`: the worker borrows a bounded slice of the global context and returns a receipt.

### 6. Context Receipt

Every worker output should include:

```json
{
  "context_pack_id": "ctxpack_...",
  "used_evidence_ids": [],
  "used_chunk_ids": [],
  "ignored_relevant_refs": [],
  "missing_context": [],
  "confidence_by_section": {},
  "context_limitations": []
}
```

The critic should reject outputs that make claims outside the context receipt.

### 7. Compaction And Worker Notes

Each worker may explore deeply, but it should return a compact note:

```text
worker_notes/<context_id>/<task_id>.md
```

Recommended note shape:

```text
Goal
Evidence Used
Findings
Mechanism
Hypotheses
Experiment Ideas
Contradictions
Open Questions
Next Context Requests
```

The parent receives worker notes, not every tool result.

## Subagent Workflow Rule

Subagents may continue research, but only inside a bounded child workflow.

Allowed:

```text
worker output
-> child_workflow_request
-> child_workflow_orchestrator approves/rewrite/rejects
-> orchestrator validates approved child tasks
-> child tasks run with same context_id
-> child outputs are merged into dispatch trace
```

Not allowed:

```text
worker starts independent session
worker invents new source universe
worker mutates global config directly
worker promotes private evidence into public fact
```

This gives depth without losing control.

## Portable Runtime Contract

### Core Rule

The core runtime must be Linux-first and OS-neutral:

```text
Python pipeline
SQLite/Postgres
JSONL artifacts
systemd/cron-compatible scheduler
WebUI
object storage backup
provider-configured AI calls
```

macOS-specific collectors are optional local adapters.

### Runtime Profiles

Runtime profiles live in `config/runtime-profiles.yaml`:

```yaml
profiles:
  local_dev:
    scheduler: manual
    db: sqlite
    private_collectors: true
    browser_mode: local_profile

  vps_public:
    scheduler: systemd
    db: sqlite_or_postgres
    private_collectors: false
    browser_mode: headless_optional

  vps_full:
    scheduler: systemd
    db: postgres
    private_collectors: opt_in
    browser_mode: playwright_persistent_profile

  portable_pc:
    scheduler: cron_or_task_scheduler
    db: sqlite
    private_collectors: opt_in
    browser_mode: user_configured
```

### Required Environment Variables

All paths should be configurable:

```text
GETINFO_HOME
GETINFO_REPO
GETINFO_DATABASE_URL
GETINFO_ARTIFACT_ROOT
GETINFO_REPORT_ROOT
GETINFO_CACHE_ROOT
GETINFO_SECRET_ROOT
GETINFO_BROWSER_PROFILE_ROOT
GETINFO_RUNTIME_STATE_DB
GETINFO_RUNTIME_PROFILE
GETINFO_RCLONE_REMOTE
```

No code should hardcode:

```text
/Users/...
/Applications/Google Chrome.app/...
/opt/getinformation/...
```

Those can appear in docs or default examples, but not as required runtime assumptions.

### Storage Portability

Portable state should consist of:

```text
config/*.yaml
SQLite DB or Postgres dump
artifacts/runs/**/*.jsonl
artifacts/reports
source_documents + document_chunks
media_assets manifest
context_packs
worker_notes
analysis_artifacts
```

Secrets and auth files are not portable artifacts:

```text
.env
.secrets/
browser profiles
~/.codex/auth.json
rclone config
provider API keys
```

They must be re-provisioned per machine.

### Browser Sources

Public pipeline should not depend on macOS Safari or AppleScript.

Use tiers:

1. API/RSS/HTML source.
2. Playwright with Chromium persistent profile.
3. Headed Playwright through Xvfb/noVNC only when necessary.
4. macOS Safari/Chrome Accessibility only as local-private adapters.

Zhihu/private browser collection should default to local/hybrid unless the user explicitly creates a VPS browser profile.

### AI Provider Portability

AI calls should route through config:

```text
CPA/OpenAI-compatible
Vertex Gemini
Gemini API key
Codex CLI / codex exec
deterministic fallback
```

No provider should be required for basic collection.
Missing model keys should degrade analysis, not crash public collection.

### Deployment Shape

Recommended portable filesystem:

```text
/opt/getinformation/
  repo/
  data/
    db/
    cache/
    browser-profiles/      # optional, not backed up by default
  artifacts/
    runs/
    reports/
    context-packs/
  secrets/
    env/
    rclone/
  backups/
```

On local machines, the same structure can live under:

```text
~/GetInformationRuntime/
```

## Implementation Roadmap

## Implemented Interfaces

Current files:

```text
src/getinfo/intelligence/context_allocator.py
src/getinfo/runtime/profile.py
src/getinfo/runtime/bootstrap.py
src/getinfo/runtime/bundle.py
scripts/bootstrap_runtime.py
scripts/export_runtime_bundle.py
scripts/import_runtime_bundle.py
config/context-policies.yaml
config/runtime-profiles.yaml
tests/test_context_allocator.py
tests/test_runtime_profiles.py
tests/test_runtime_bootstrap.py
tests/test_runtime_bundle.py
docs/operations/portable-runtime-runbook.md
```

Bootstrap a machine:

```bash
python scripts/bootstrap_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
```

Run locally with a portable runtime home:

```bash
export GETINFO_RUNTIME_PROFILE=portable_pc
export GETINFO_HOME="$HOME/GetInformationRuntime"
python scripts/bootstrap_runtime.py --profile portable_pc
python scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml --dry-run
python scripts/run_webui.py --host 127.0.0.1 --port 8765
```

Subagent dispatch now supports context allocation when `workflow_policy.context_allocation.enabled=true`.
Each allocated worker task gets:

```text
context_pack_id
context_pack
require_context_receipt
```

When receipt is required, worker output must include:

```json
{
  "context_receipt": {
    "context_pack_id": "cp_...",
    "used_evidence_ids": [],
    "used_chunk_ids": [],
    "missing_context": []
  }
}
```

The validator rejects receipts that cite evidence or chunks outside the allocated pack.

### P0: Context Allocator

Implemented:

```text
src/getinfo/intelligence/context_allocator.py
tests/test_context_allocator.py
config/context-policies.yaml
```

Implement:

- token estimate
- context item scoring
- pack generation by worker type
- context receipts
- pack artifact writing

### P0: Runtime Profiles

Implemented:

```text
config/runtime-profiles.yaml
src/getinfo/runtime/profile.py
tests/test_runtime_profiles.py
```

Implement:

- profile loading
- path resolution
- environment overrides
- feature flags for private/browser collectors

### P1: Path Cleanup

Replace hardcoded platform paths with:

```text
GETINFO_BROWSER_EXECUTABLE
GETINFO_BROWSER_PROFILE_ROOT
GETINFO_RUNTIME_STATE_DB
GETINFO_RUNTIME_PROFILE
```

Keep macOS paths as default examples only.

### P1: Portable Bootstrap

Implemented:

```text
scripts/bootstrap_runtime.py
scripts/export_runtime_bundle.py
scripts/import_runtime_bundle.py
docs/operations/portable-runtime-runbook.md
```

Bootstrap should:

- create directories
- write a non-secret env file
- never write API keys, browser auth, or provider secrets
- export/import portable config, contracts, reports, run artifacts, optional cache, and optional Postgres dump
- later initialize DB, install systemd units, print cron commands, and verify WebUI startup

### P2: Context-Aware Subagent Expansion

Update agent dispatch:

- worker receives `context_pack_id`
- worker output must include context receipt
- child workflow request must cite parent pack
- critic checks claims against receipt

## Acceptance Criteria

- A worker can receive a task-specific context pack without the full evidence universe.
- A worker can request a child workflow without leaving the shared context.
- The parent can synthesize from worker notes and context receipts.
- A run can be copied from one machine to another using DB dump + artifacts + config.
- Public-source pipeline runs on Linux without macOS dependencies.
- Private browser sources are opt-in adapters, not core runtime requirements.
- Missing AI keys degrade analysis but do not stop collectors.
