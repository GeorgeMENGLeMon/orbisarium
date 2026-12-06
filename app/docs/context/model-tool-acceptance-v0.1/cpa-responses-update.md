# CPA Responses And Current Model Routing

Verified 2026-10-07, Asia/Shanghai. This is a bounded operational update, not a
new domain/UI contract or authorization to start monitoring.

## Current Configuration

| Use | Model | Requested effort | Transport |
| --- | --- | --- | --- |
| Primary research/tool agent | `gpt-6.1-sol` | `xhigh` | Responses |
| Bounded extraction worker | `gpt-6-luna` | `max` | Responses |

Existing research roles retain their `high`/`xhigh` depth requirements; switching
their model does not reduce those requirements. Model-policy ranges allow Sol
`medium` through `xhigh`, but the primary acceptance route requests `xhigh`.
Luna is fixed at `max`. No automatic Sol-to-Luna fallback was added.

Removed stale `gpt-5.4-mini` from operator overrides, mechanical routing and the
implicit mid/extraction alias. Removed unserved old generic GPT-5.6/GPT-5.4
operator choices as well. `.env.example`, CPA defaults, non-experiment CPA role
pins and the actual local provider environment now agree. The local credential
and endpoint values were preserved. Secret files/backups are outside Git.

The July discovery catalogue in `config/models.yaml`, old experiment definitions
and previous acceptance receipts remain historical records, not newly verified
routes. In particular, a July `live_generation_passed` entry is not today's tool
acceptance or evidence that an unavailable mini is still selected. Non-CPA Codex
CLI and other-provider defaults were not migrated in this pass.

## Why The API Changed

Current [official model migration guidance](https://developers.openai.com/api/docs/guides/latest-model#gpt-6-astra-update-api-and-model-parameters)
requires Responses for GPT-6.1 Sol tool calling. GPT-6 Luna supports Chat
Completions function calling only without reasoning; reasoning plus tools uses
Responses. Reasoning requests must omit unsupported sampling/log-probability
parameters. The new SDK path sends none of them.

The adapter uses `OpenAIResponsesModel`, explicit model/credentials, requested
effort and `store=false`. Native reasoning/function-call/output continuation
items stay in memory. Encrypted reasoning continuation is requested only for
that in-memory round trip, as described in the [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning#keeping-reasoning-items-in-context).
Neither hidden reasoning nor encrypted content enters application/export traces.
An explicitly selected legacy Chat Completions adapter remains for compatible
historical models; current reasoning/tool models reject that selection.

These are API compatibility requirements, not proof that CPA reproduces the
official service. Returned model IDs, tokens and effort are gateway observations;
upstream identity, actual reasoning execution and billing remain unverified.
CPA does not automatically supply Codex's harness or ChatGPT's product tools.

## Concrete Defects And Repairs

1. The actual local environment selected an unavailable mini despite repository
   defaults. Active environment/default/operator routing is now consistent.
2. The older live Sol call dropped `transform: day_date` from an accessed source
   pointer. Exact provenance validation correctly rejected it; its generic
   permission error gave the model too little guidance to repair the call.
   Tool failures now return safe field/code feedback and instruct the model to
   copy the complete pointer. The host does not silently fix citations.
3. A rejected analysis write was followed by `analysisArtifactId: null`, or an
   empty final answer. The existing required-draft/citation rules stay strict.
   One bounded final-answer repair uses successful conversation/tool history,
   the schema and safe validation feedback. It does not insert an answer or
   fabricate IDs. Both attempts share the existing 12-model-turn budget.
4. HTTP 408 remains a separate upstream/gateway failure in the pre-package-update
   Responses run. It is not explained by the invalid citation or a client
   deadline: the gateway returned `request_timeout` before the 180-second client
   timeout. The underlying provider cause is not established. Transport retries
   remain disabled in this acceptance client; evidence gates are not weakened.

The error-feedback and answer-repair fixes pass deterministic regressions. That
does not establish successful live recovery if a provider request fails before
the model reaches those steps.

## CPA Package And Authentication

CPA was upgraded from 8.0.10 to **8.0.15**, the current Homebrew formula after
refreshing package metadata. Only CPA was upgraded/restarted. It listens on
`127.0.0.1:8317`; management reports one active credential. New backup copies of
the configuration, auth directory, executable and service definition are in a
private local backup directory, with group/other access removed.

The upstream [GitHub release](https://github.com/router-for-me/CLIProxyAPI/releases/latest)
was **8.0.17** when checked, ahead of Homebrew. Do not describe the installed
8.0.15 as the newest upstream release. The [release comparison](https://github.com/router-for-me/CLIProxyAPI/compare/v8.0.10...v8.0.17)
includes Responses compatibility, tool-field, citation, stream-completion and
auth-refresh changes. No unreleased patch or unmanaged binary was installed.

## Live Results

### Responses On CPA 8.0.10

The explicitly configured Sol ran 11 requests. Native structured calls,
sequential continuation, protocol error recovery, usage and SSE passed. The
autonomous ReAct task successfully performed 14 Library/object/evidence reads,
then received HTTP 408. The independent injected tool failure was retried,
followed by another upstream 408. No draft, final answer or proposal resulted.

The explicit Luna reference ran three requests: native calls and the retry were
observed, but the final protocol continuation returned HTTP 408. Its research
workflow was not attempted and was not silently replaced. Sol was **PARTIAL**;
Luna's run was **FAIL**. Canonical state and protected files stayed unchanged.

### Protocol Recheck On CPA 8.0.15

Both Sol `xhigh` and Luna `max` passed all eight capability checks: native calls,
structured arguments, sequential turns, tool-result continuation, tool-error
recovery, reported usage, SSE and native calls delivered through SSE. Four
requests per model were used. The streaming test verifies a completed response
with a native call, not every possible incremental-delta representation.

### Autonomous Sol Task On CPA 8.0.15

**Overall: PARTIAL. Complete research answer: FAIL; proposals and approval: PASS.**
Sol autonomously performed 16 successful Library/object/evidence reads and
created two pending proposals: a source-checkable ReAct reliability question
and an explicitly unproven research connection. Both retain internal evidence
and complete source pointers, require approval and have `canonicalMutation=false`.
The next request, before storing analysis or producing a validated final answer,
returned HTTP 408 (`request_timeout`) after about 105 seconds. It was not a
180-second client timeout or a reported output-limit truncation. No successful
final report or live final-answer repair was demonstrated.

The independent approval probe used the actual model-created pending question.
The model requested `save_research_question_thread`; the SDK paused at
`approval_required`. The callback executed zero times, no grant was supplied,
and an unapproved host commit was denied. Canonical state stayed unchanged.

Seven requests were used, under the explicit ten-request/600-second workflow
limit. The earlier injected-failure campaign was not repeated; Luna's complete
research task was not rerun after the upgrade. Do not combine separate successes
into a claimed end-to-end PASS. No automatic retries/fallbacks or further model
requests were made after this bounded task.

## Receipts And Validation

- [Compact update receipt](cpa-responses-update.json).
- [Pre-package-update Responses campaign](../../../artifacts/runs/2026-10-07/cpa-responses-update-01/acceptance.json).
- [8.0.15 protocol-only recheck](../../../artifacts/runs/2026-10-07/cpa-8015-responses-protocol-01/protocol-acceptance.json).
- [8.0.15 Sol task](../../../artifacts/runs/2026-10-07/cpa-8015-sol-workflow-01/acceptance.json).
- [Application read validation](../../../artifacts/runs/2026-10-07/cpa-responses-read-validation/validation.json).

Full traces and isolated acceptance databases are ignored local artifacts. The
compact receipt is a sanitized acceptance summary, not a new frozen UI model.
This update made 29 model requests; 25 responses supplied usage totaling 64,463
gateway-reported tokens. This excludes earlier historical campaigns.
Failed/missing usage and billing are unknown, not zero cost.

Fresh validation: **2689 backend tests passed, 41 skipped**; **26 isolated
SDK/acceptance tests and 80 fixture tests passed**; application read validation
and strict generated TypeScript read-model checks passed. An initial full run exposed two old route
expectations; those tests were updated for the authorized model change and the
entire backend suite was rerun successfully.
All 44 internal links in the changed Markdown files resolved; changed JSON/config
parsed, Python compilation and whitespace checks passed. A scan of all 26
changed/untracked repository files found no actual local credential values,
databases, caches or auth files. The compact receipt contains no hidden-reasoning
or credential fields. Local raw CPA diagnostics are not exported.

The existing Workbench database and frozen design bundle remain unchanged.
No monitoring, collector, timer, frontend/Figma, cloud resource, canonical fact,
domain contract, schema or migration change was made. No commit/push was made.
