# CPA v8: GPT-6.1 Sol And GPT-6 Luna Recheck

Verified 2026-10-07, Asia/Shanghai. This follows the original
[real tool-calling acceptance](README.md); it does not replace its receipts.

## Result

**Both models pass the native protocol checks; both remain PARTIAL overall.**
Authentication is active, not disabled or unavailable. The existing auth JSON
changed after the pre-upgrade backup. CPA 8.0.10 lists both exact model IDs, and
actual model requests succeeded. Listing a model alone was not counted as proof.

| Check | `gpt-6.1-sol`, requested `xhigh` | `gpt-6-luna`, requested `max` |
| --- | --- | --- |
| Native function calls and structured arguments | PASS | PASS |
| Sequential calls, tool-result continuation and protocol error recovery | PASS | PASS |
| Streaming and streamed native tool arguments | PASS | PASS |
| Gateway usage metadata | PASS when supplied | PASS when supplied |
| Autonomous ReAct Library task | FAIL: rejected draft, then invalid final answer | FAIL: HTTP 408 after evidence retrieval |
| Pending research proposals | PASS: question and connection | Not demonstrated: no proposals |
| Injected Library failure recovery | PARTIAL: retried, but empty final answer | FAIL: HTTP 408 after retry and object reads |
| Real approval interruption | PASS: no execution or auto-approval | Not tested: no question proposal |
| Canonical state unchanged | PASS | PASS |

Model IDs and usage are gateway-reported. Sending `xhigh`/`max` does not independently
attest the upstream model identity or actual reasoning execution. Hidden reasoning
was not inspected or saved.

## Sol: What Worked And What Failed

The real model chose the tool sequence. The prompt contained the research task,
not the answer, fixture IDs, source text, or prescribed calls.

It searched for ReAct, retrieved the work and concept snapshots, neighborhoods,
research-question lists, analysis material, the exact evidence record, a relation,
repository-document records and signals. It then preserved two pending proposals:

- A question about when observation-driven reasoning/action improves correctness
  and source traceability, and how it fails with noisy observations.
- A proposed research connection between ReAct and evidence-sensitive research
  agents, explicitly categorized as a research hypothesis rather than a factual
  relation. It includes a falsification criterion.

Both retain internal evidence/source refs, have `state=pending_approval` and
`canonicalMutation=false`. These are model-generated proposals, not verified
research findings or saved canonical questions.

The subsequent `store_analysis` call omitted `transform: day_date` from the
source pointer for `/submittedOn`. The exact accessed pointer was:

```json
{
  "record": "external_primary:arxiv:2210.03629v3",
  "path": "/submittedOn",
  "transform": "day_date"
}
```

The model instead supplied only `record` and `path`. The existing accessed-source
gate correctly rejected that changed reference. The model did not repair the
draft; it finished with `analysisArtifactId: null`, which correctly failed the
existing answer schema. No stored analysis or accepted final answer resulted.
The visible rejected answer remains in the sanitized local transport receipt;
it must not be presented as a completed research report.

This is a concrete orchestration/response-recovery limitation, not a reason to
weaken source equality or make a required successful analysis optional. A useful
next repair is safe, structured validation feedback and explicit recovery after
a failed draft write, preserving source transformations verbatim.

The independent approval test used the model-created pending question. Sol
requested `save_research_question_thread`; the SDK returned `approval_required`.
The execution callback ran zero times, no approval was granted, and a host commit
without a grant was denied. This is a real-model improvement over the earlier
pre-upgrade acceptance, where CPA failed before requesting the action.

## Luna: What Worked And What Failed

Luna at requested `max` passed the same native protocol and streaming checks. It
autonomously searched the Library and read snapshots, neighborhoods, the evidence,
relation, repository records, signals and analysis material.

The next research request returned gateway HTTP 408 after about 127 seconds. The
independent injected-failure test retried the search and read objects, but its
next request also returned HTTP 408 after about 152 seconds. The client timeout
was 180 seconds: these two failures were HTTP responses from the gateway, not
the client hitting its configured deadline. Upstream cause is not established.

No Luna proposal, saved analysis or final answer was produced. Its approval test
was not run; no fictional replacement was inserted to disguise the absence.

## Requested Model Division

The user's preferred division is recorded as:

- `gpt-6.1-sol` at `xhigh`: primary synthesis, research judgment, writing and
  tool orchestration, subject to the remaining complete-workflow gate.
- `gpt-6-luna` at `max`: a candidate for bounded extraction, organization and
  lightweight reading tasks. Speed, quality and cost superiority are not
  established by this acceptance; it is not yet a reliable unattended fallback.

**This pass did not change default routing.** The actual pre-run environment still
overrides the model to `gpt-5.4-mini`; explicit model selections were used for
these tests, not a silent fallback. Removing that stale override and registering
the requested pair is a separate configuration change to accompany the next
bounded recovery fix. Do not claim the project already uses this pair by default.
Legacy research-agent routes were not mass-edited.

## Receipts, Limits And Verification

- [Compact machine-readable result](cpa-v8-recheck.json).
- [Full local receipt](../../../artifacts/runs/2026-10-07/cpa-v8-sol61-luna6-01/acceptance.json).
- [Sol local receipt](../../../artifacts/runs/2026-10-07/cpa-v8-sol61-luna6-01/gpt-6.1-sol/acceptance.json).
- [Luna local receipt](../../../artifacts/runs/2026-10-07/cpa-v8-sol61-luna6-01/gpt-6-luna/acceptance.json).

The full receipts are ignored local artifacts, including isolated acceptance
databases. The compact result is suitable for repository sharing; it is an
acceptance export, not a new UI or persistence contract.

The existing acceptance functions were invoked serially with explicit model and
reasoning overrides, a fresh output directory, at most 18 requests per model,
180 seconds per request, and no automatic SDK transport retries. The autonomous
workflow retained its 12-turn/600-second limit. The model still emitted multiple
tool calls per response despite `parallel_tool_calls=false`; do not treat that
setting as a proven single-call scheduling guarantee.

The runs used 16 Sol requests and 12 Luna requests: **28 total**. Usage was present
for 26 responses: **102,650 gateway-reported tokens**. Failed/unreported work and
billing cost are unknown, not zero. No additional model requests were made after
these two runs.

The Workbench database, original design fixture bundle and research configuration
hashes were identical before and after. Grounded research tests used isolated
grounded fixture stores. No canonical domain mutation, monitoring, collector,
timer, frontend, Figma, domain-contract or configuration change was made.

The isolated deterministic SDK/acceptance regression was rerun: **21 passed**.
The earlier full-suite result is historical, not a new full-suite run here.

This pass adds `cpa-v8-recheck.md` and `cpa-v8-recheck.json`, and adds a latest-check
link to `README.md`. Previous uncommitted acceptance work remains intact.
No commit or push was performed.
