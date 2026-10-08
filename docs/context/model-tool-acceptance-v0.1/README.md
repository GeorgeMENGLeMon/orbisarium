# Real Model Tool-Calling Acceptance

Verified 2026-10-07, Asia/Shanghai. This is an operational acceptance report,
not a new domain contract, a production rollout, or a research result.

Latest operational update: [current model routing and Responses migration](cpa-responses-update.md).
It removes the unavailable active mini override, registers the requested model
pair and records newer checks without replacing the historical receipts below.

## Verdict

This section records the original checks before the CPA v8 upgrade. For the
subsequent auth refresh and explicitly requested GPT-6.1 Sol / GPT-6 Luna tests,
see [CPA v8 recheck](cpa-v8-recheck.md). Original receipts below are retained.

**Configured CPA: FAIL. Separate CPA/Sol reference: PARTIAL.**

The environment actually requests `gpt-5.4-mini` through
`http://127.0.0.1:8317`, Chat Completions. Both recorded attempts returned
HTTP 502, `unknown provider for model gpt-5.4-mini`. No native-tool capability
can be established for that unavailable model. The configuration was not edited.

The repository's existing `cpa_primary` driver names `gpt-5.6-sol`. It was used
only as an **explicitly separate reference**, on the same CPA gateway, with
`xhigh` reasoning requested. There was no silent provider/model fallback.
Returned gateway model IDs were `gpt-5.6-sol`; upstream routing and actual
reasoning effort are not independently attested.

## Capability Matrix

| Capability | Configured mini | Sol reference |
|---|---|---|
| Native function calls | Blocked by model routing | PASS: native function call IDs/names |
| Structured arguments | Not testable | PASS: nested object, integer, boolean, array |
| Sequential multi-turn calls | Not testable | PASS: initial call and model-chosen retry |
| Tool result continuation | Not testable | PASS: final reply retained a tool-only confirmation |
| Tool errors | Not testable | Protocol recovery PASS; Library recovery PARTIAL |
| Usage metadata | Not available | PASS when supplied by gateway, including streaming |
| Streaming | Not testable | PASS: SSE chunks and reconstructed native arguments |
| Complete ReAct research task | Not started | FAIL: EOF, then timeout on the bounded retry |
| Real-model pending proposal | Not started | Not demonstrated: separate probe returned HTTP 408 |
| Real-model approval pause | Not started | Not demonstrated: HTTP 500 before tool invocation |

The protocol echo probe uses deliberately artificial values, not Library
facts. Its prescribed protocol round trip is **not** the autonomous research
workflow. It cannot establish that the complete research task passed.

Machine-readable observations: [ModelRuntimeCapabilities](model-runtime-capabilities.json).
Design-facing saved cases: [agent-run-fixture.json](agent-run-fixture.json), about 21 KB.
Model outputs/proposals, if present, are unverified interpretations, never
canonical research truth. The fictional approval fixture is separately labeled.

## Complete Trace Summary

The live task was exactly:

> Find ReAct in my Library, explain what it is, show the strongest evidence-backed
> connections, and identify one unresolved research question worth preserving.

A supplementary instruction requested a pending research connection and a
pending question, without promoting any fact. The existing agent instructions
required a source-bound draft and a validated answer. The prompt did not contain
the ReAct answer, fixture IDs, evidence text, or a prescribed tool sequence.

**Attempt 1:** the model chose `search_library(ReAct)`. After the real search
result, CPA returned HTTP 500. The local gateway's matching error record reported
`unexpected EOF`. No analysis or proposal was produced.

**Attempt 2:** the model autonomously chose:

1. `search_library(ReAct)`.
2. `get_entity_snapshot(fixture_concept_react)`.
3. `get_entity_snapshot(fixture_work_arxiv_2210_03629)`.
4. `get_local_neighborhood(fixture_concept_react)`.
5. `list_research_questions(fixture_concept_react)`.
6. `get_signals(fixture_concept_react)`.
7. `get_analysis_material(fixture_concept_react)`.
8. `get_repository_document(fixture_document_react_index)`.
9. `get_repository_document(fixture_document_react_guide)`.

Items 2–9 were emitted in one native response despite requesting
`parallel_tool_calls=false`. Current callbacks perform synchronous transactions,
but the gateway did **not** honor single-call-per-response behavior. Multiple
sequential model turns were nevertheless observed. Do not infer reliable
single-call scheduling from this model setting.

The tools returned `fixture_evidence_react_method` and exact source pointers,
including `external_primary:arxiv:2210.03629v3`. Evidence is bounded to method
naming/abstract metadata, **not benchmark validation or independent replication**.
No canonical research question was returned. After these real reads, the next
request hit the 90-second client timeout. No valid final answer, stored analysis,
or proposal was generated. We did not fabricate a replacement answer.

**Failure tests:** the first `search_library` callback was deliberately made to
raise `TimeoutError` inside its transaction. In both real runs the model retried
and obtained real results. Canonical state and proposals stayed unchanged.
However, the gateway subsequently returned an empty final answer, so the complete
Library failure-recovery case is **PARTIAL**, not a successful user-facing answer.
The first saved attempt predates this stricter final-text check and retains its
original recovery-only PASS; this report uses the stricter interpretation.

**Proposal-only probe:** a separate five-tool agent, with 180 seconds per request,
attempted to identify and preserve a source-bound connection/question. CPA
returned HTTP 408 before a tool call. No proposal was created. An initial harness
error while preparing the fictional approval fallback was recorded and fixed:
the fixture must carry a resolvable fictional source pointer, not an empty scope.
This repair did not change the frozen model or a domain quality gate.

**Approval-only probe:** an explicitly fictional question was prepared in a
separate synthetic database. A real Sol request was asked to invoke
`save_research_question_thread`, marked `needs_approval=True`. CPA returned
HTTP 500 `unexpected EOF` before a call was emitted. There was no approval event,
no execution callback, and no auto-approval. Deterministic SDK tests demonstrate
the actual interruption and host-side denial, but that is not a live CPA PASS.

## Receipts And Safety

Full sanitized receipts are local, ignored run artifacts, not committed databases:

- [Attempt 1](../../../artifacts/runs/2026-10-07/cpa-native-tools-acceptance-01/acceptance.json).
- [Attempt 2](../../../artifacts/runs/2026-10-07/cpa-native-tools-acceptance-02/acceptance.json).
- [Proposal-only attempt](../../../artifacts/runs/2026-10-07/cpa-native-tools-supplemental-01/supplemental-acceptance.json).
- [Approval-only attempt](../../../artifacts/runs/2026-10-07/cpa-native-tools-approval-01/supplemental-acceptance.json).

Each run directory retains transport metadata and public tool inputs/results,
or deliberate summaries in the small export. They contain no API key, request
headers, raw provider-response dump, hidden reasoning, or serialized SDK RunState.
SDK external tracing is disabled. The SDK and its dependencies remain isolated
from the existing FastAPI environment.

There were **24 receipted model requests**, with usage present for 18:
**26,531 reported tokens**. Failed/unreported work is unknown; these totals are
not a bill, credit balance, or zero-cost guarantee. Preliminary reachability and
small routing/visible-text diagnostics were separate from the persisted runs.
No additional model requests were made after the approval failure.

Every completed comparison preserved canonical domain state. The actual Workbench
database and original design bundle retain their pre-run SHA-256 values:

```text
Workbench DB: c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2
Design bundle: ae71276697c6126e7cdf2e2e19ec650576dbc6e3e10382227d6429a55ccf0489
```

No frontend, Figma, read-model contract, domain model, migration, production
routing/configuration, monitoring, collector or timer was changed. Approval
requests are an acceptance-only surface; production tools still exclude
canonical promotion. No artifact was deleted.

## Bounded Runtime Repairs

- The SDK adapter can receive explicit model settings while remaining provider-neutral.
- Expected tool failures return a sanitized error to the next model turn;
  unexpected defects still fail the run. The existing transactional registry
  rolls back a failed operation before the error is returned.
- Cancelled runs retain an audit. Missing objects use the actual `LookupError` boundary.
- SDK aggregate usage alone is no longer labeled verified provider usage.
- Safe logging is configured before SDK import, even if the shell enabled payload logging.
- Stream consumption has a wall-clock deadline; unsafe proposals cannot yield PASS.

## Replay And Export

Live checks require an explicit opt-in, existing CPA credentials, a fresh output
directory under `artifacts/runs/`, and the isolated SDK interpreter. They do not
run during normal tests or start a service:

```sh
PYTHONPATH=src output/research-agent-sdk-venv/bin/python scripts/research_model_tool_acceptance.py \
  --run-live \
  --bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --output-root artifacts/runs/<date>/<fresh-run-id> \
  --reference-model gpt-5.6-sol
```

Each ordinary runtime permits at most 32 requests with no automatic transport
retries, 90 seconds per request, 12 research turns, and a 600-second workflow
deadline. Streaming is bounded to 120 seconds of consumption. Independent
supplemental probes permit nine requests at most, with 180-second request limits.
`--supplemental-only --approval-only` performs only the explicitly fictional gate.
Changing these bounds requires a new run, not rewriting an old receipt.

The small exports are deterministically regenerated **without network calls**:

```sh
python3 scripts/export_model_tool_acceptance.py \
  --attempt artifacts/runs/2026-10-07/cpa-native-tools-acceptance-01/acceptance.json \
  --attempt artifacts/runs/2026-10-07/cpa-native-tools-acceptance-02/acceptance.json \
  --supplemental artifacts/runs/2026-10-07/cpa-native-tools-supplemental-01/supplemental-acceptance.json \
  --approval artifacts/runs/2026-10-07/cpa-native-tools-approval-01/supplemental-acceptance.json \
  --output docs/context/model-tool-acceptance-v0.1
```

## Verification And Next Gate

- Full existing backend suite: **2,684 passed, 41 skipped**; the two SDK modules
  are intentionally skipped in that environment.
- Separate optional SDK acceptance/regression tests: **21 passed**.
- Existing application/tools/read-API regression: **32 passed**.
- Offline slice regression: **36 passed**.
- Existing fixture validation tests: **80 passed** (13 original + 67 model/export).
- Strict TypeScript checks: existing design-export contract and seven actual
  application read responses passed. Python compilation passed.
- Final export, link, secret and unchanged-file checks are recorded in
  [validation.json](validation.json).

Before API/frontend AI integration, explicitly resolve the stale CPA model
override, diagnose gateway EOF/408/timeouts and empty finals, then repeat the
same bounded acceptance. The current evidence does not justify enabling
autonomous research or presenting a complete AI experience.

## Exact Repository Files

New:

- `src/getinfo/ai_tools/cpa_runtime.py`
- `scripts/research_model_tool_acceptance.py`
- `scripts/export_model_tool_acceptance.py`
- `tests/test_cpa_tool_acceptance.py`
- `docs/context/model-tool-acceptance-v0.1/README.md`
- `docs/context/model-tool-acceptance-v0.1/agent-run-fixture.json`
- `docs/context/model-tool-acceptance-v0.1/model-runtime-capabilities.json`
- `docs/context/model-tool-acceptance-v0.1/validation.json`

Modified:

- `src/getinfo/ai_tools/sdk_agent.py`
- `tests/test_research_agent_sdk.py`

No commit or push is part of this acceptance request. Run-state databases,
caches, credentials and raw gateway logs remain excluded.
