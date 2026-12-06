# CPA Final Generation Recovery

Verified 2026-10-08, Asia/Shanghai. This follows the Responses checkpoint
**`ecfa7ea`**, pushed to **`codex/workbench-learning-01`**, not `main`.
The frozen architecture/read contracts and Approved Figma remain unchanged.

## Outcome

**Saved-context recovery: PASS. Fresh complete acceptance: NOT RERUN.**

The configured `gpt-6.1-sol`, requested `xhigh`, completed the previously blocked
generation tail using opt-in SSE. It chose `store_analysis`, successfully stored
one draft, then returned a complete answer accepted by the existing exact-source,
evidence, proposal, existing-question and analysis-ID checks. No final-answer
repair, model fallback, lower reasoning or host-written answer was needed.

This is evidence that the generation tail can complete. It is not proof of
production reliability, a completed formal report, or a new uninterrupted
end-to-end PASS. Historical failed receipts remain unchanged.

## Controlled Diagnostic

The failed request had 41 native conversation items, the already-retrieved tool
results and two already-created proposals. The diagnostic read the private CPA
failure log in memory, retained native encrypted continuation in memory only,
and made two generation-only calls with the same request input, requested model,
effort, tools and 4,000-output-token setting. No returned tools were executed.

| Response mode | Observation |
| --- | --- |
| Nonstream | HTTP 408 `request_timeout` after 178.889 seconds |
| SSE | Completed after 52.765 seconds; native `store_analysis` call; usage present |

The input hash and allowed result metadata are in the
[sanitized receipt](cpa-final-generation-diagnostic.json). A sequential pair is
not a randomized reliability experiment: upstream variation remains a possible
explanation. The exact provider/gateway timeout cause is **not established**.
The diagnostic does not equate requested output settings with attested upstream
enforcement. No global CPA retry, timeout or service configuration was changed.

## Bounded Adapter Change

`CpaSdkRuntime(..., stream_responses=True)` lets the existing SDK consume a
completed native Response assembled from SSE. Default callers remain unchanged.
It changes transport reception, not the provider-neutral domain/tool boundary.

- One model request is still one budgeted request; no retry/fallback is added.
- Native calls and encrypted continuation return untouched to the SDK in memory.
- Only `response.completed` with `status=completed` is accepted.
- Missing completion, failed/incomplete events and deadline expiry fail closed.
- The stream closes on completion, failure and cancellation/deadline.
- Receipts contain event counts, first-event/total latency, public tool calls and
  usage. Partial text, reasoning deltas and encrypted content are not exported.

The default SDK research runner remains nonstream unless its caller explicitly
selects this acceptance transport. There is no new frontend streaming API.

## Resume Evidence

A SQLite backup of the previous **isolated acceptance store**, not the Workbench
database, supplied the old audit/proposals. The stored audit was checked against
the saved receipt before its accessed objects, exact source pointers and evidence
were reused. The restored context was not expanded with a host-written answer.

The model selected its next action from the original tool allowlist. No prior
search, collection, proposal or approval action was rerun.

| New request | Result | Duration |
| --- | --- | --- |
| 1 | Native `store_analysis`; one stored draft | 47.218 seconds |
| 2 | Complete final JSON; existing citation validation passes | 30.010 seconds |

Draft ID: `analysis_efdd11ab5c1d6a5c3eb69f40`. The answer preserves
`fixture_evidence_react_method` and complete source pointers, including
`transform: day_date`. It explicitly separates the supported paper-to-method
relation, catalogue association, unresolved person identity and unproven research
connection. It correctly reports no existing canonical ReAct question.

The two original pending proposals are unchanged:

- `proposal_9c921b9cac54b5eb059dce2b`: research question.
- `proposal_9036c82974a16b7fc560a23e`: research-connection hypothesis.

Neither is approved or promoted. Canonical state, Workbench DB, frozen design
packet and original acceptance database are unchanged. The first resume setup
used an incorrect assumed audit ID and stopped before any model request; the
successful attempt uses the actual stored audit ID.

Across the diagnostic and successful resume: **4 new model requests**, 3 responses
with usage, **54,636 gateway-reported tokens**. Failed-request usage and cost are
unknown, not zero. No additional model campaign was started.

## Validation And Handoff

- Eight added SSE regression cases cover completion, incomplete/error endings,
  missing completion, deadline cleanup and legacy transport rejection. Seven
  were observed failing before their fixes; legacy rejection passed after the
  initial transport change. The final SDK/acceptance suite has **34 passing tests**.
- **28 application/tool tests + 4 read-API tests** pass.
- The checkpoint recheck passed **162 routing/domain tests**, **67 frozen/export
  fixture tests**; **13 original grounding tests** also pass in this pass.
- Application read validation and strict generated TypeScript checks pass.
- Protected hashes remain unchanged. Full backend-suite results in the previous
  update are historical; this pass runs focused regressions, not that full suite.

The [Make prompt](../prompts/figma-make-read-research-bridge-v0.1.md) hands off the
existing approved read-only journey and a **plan-only** minimal AI interaction.
Use the current receipt for recovered-draft state; do not relabel historical
failures or show model proposals as canonical ResearchQuestions. HTTP AI-run and
approval-command endpoints are still absent. No frontend or Figma implementation
or visual acceptance is claimed.

Next: review the Make interaction plan, then integrate the already-existing
read-only research projections into the approved UI. A later fresh, bounded
real-model workflow can test streaming beyond this saved-context recovery.

Full local traces are ignored, not required by Make:

- `artifacts/runs/2026-10-08/cpa-final-generation-transport-01/diagnostic.json`
- `artifacts/runs/2026-10-08/cpa-final-generation-resume-02/acceptance.json`
- `artifacts/runs/2026-10-08/cpa-stream-read-validation/validation.json`
