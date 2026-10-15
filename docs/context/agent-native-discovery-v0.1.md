# Agent-native Discovery V0.1

Status: local manual pilot; initial, continuation and post-restart recovery runs
completed. Frozen domain and
`ui-read.v0.1` contracts and Approved Figma are unchanged. No new timers/cloud
resources are enabled; the approved A1 follow-up disables the old macOS trigger.

## What Is Usable

The existing Workbench can start a question in Activity, show a saved research
draft in Reader, inspect captured versions/evidence in Context, continue a prior
task and review proposals. Sources go through the existing public transport and
Workbench `SourceDocument`/`DocumentVersion` repository. No parallel article or
identity database is introduced.

The first Agent Memory / Context Engineering investigation retained five public
HTML versions, including one paper's v1 and v2, six exact new quotes, a readable
draft and one pending research-question proposal. Its six quotes were checked
against hash-verified clean representations; all fifteen draft provenance pointers
resolve. The model inspected the existing audited Library subset, prior work and
counterevidence. This is source-bound interpretation, **not independent replication,
proof of novelty**. The user judged the continuation worth pursuing and explicitly
selected a version/evidence-chain audit, not a new benchmark or GPU experiment.

The second complete investigation retained seven further source versions, reused
prior exact evidence and saved two pending proposals. Its substantive contribution
was to narrow the initial novelty assessment: first establish implementation/source
lineage and existing evaluation coverage. Author disclosures are not independent
reproductions or proof about every historical run.

Two preceding attempts are retained as failures: a provider output-schema rejection,
then a native MCP approval-policy mismatch. Neither is counted as successful research.
Later recovery attempts exposed SQLite concurrency failures; saved drafts/materials
were retained, but partial/failed runs are not relabelled successful.

The final recovery completed after restart: fifteen business calls, two reused
versions, three checked exact quotes, five resolved source pointers and no new URL
captures/proposals/approvals. A missing repository-object lookup was recovered through
Library search, rather than faked. Its 792-character draft distinguishes what a
saved author disclosure establishes from what still needs original implementation
hashes and run manifests. Host receipt: exit zero, unchanged canonical state,
reported 218,495 tokens, cost unknown, no provider fallback. The draft's warning
that research is not accepted concerns unresolved scientific provenance; it does
not override or replace the separate execution receipt.

## Boundaries

- GetInformation owns task IDs, goals, drafts, materials, proposals and history.
  The native Codex thread ID is execution metadata, not product identity.
- Explicit Continue can resume a journal-bound compatible native session, while
  keeping a new product run, audit, budgets and MCP process. Account/workspace,
  grounded seed, policy/instructions and tool-schema fingerprints must match.
  Actual run binding is checked through the tool before the model turn. Stale
  branch reuse, changed scope and archived/missing/active sessions fail closed;
  no silent fresh-thread fallback. Unbound legacy history requires explicit fresh
  Start. Native terminal turn IDs/status are checkpointed without loading history
  items/reasoning; external additions/rollback and missing checkpoints are rejected.
  At most 200 turns are checked; durable product records remain the handoff source.
- Official `openai-codex==0.162.1` and MCP run in a separate environment. Existing
  ChatGPT login is reused; API-key/provider fallback is disabled. CPA stays separate.
- Effective config, exact MCP catalog, disabled shell/apps/host skills, read-only
  sandbox and explicit deny handler are checked before model execution. The SDK's
  permissive default approval handler is not used. Only allowlisted noncanonical
  application tools are preauthorized; canonical approval capabilities are absent.
- The native Code Mode host is a required tool broker, not an unrestricted Node
  process. Live canaries observed no process/require/fetch access, no private-canary
  read, a rejected write and real native search. These are bounded capability tests,
  not a claim to have formally proved every native runtime behavior.
- One active investigation, 1,200-second wall limit, forty reserved business calls,
  twenty public capture attempts, forty-eight underlying transport requests and a
  thirty-MB transport budget. Failed calls count. A supervisor and orphan deadline
  stop owned workers; remaining business/capture budgets are visible to the model.
- Source text and previous model interpretations cannot grant permissions. Exact
  quotes and accessed references are checked before saving a draft/proposal.
- New document observations do not revise facts. A changed retained version may
  create a CandidateChange, never a verified Signal/assertion automatically.
- Approve/reject requires local session/Origin protection and the exact reviewed
  proposal hash. Repeated/stale approval fails. Keeping a research-connection or
  tracking-source candidate does not verify a relation or activate a subscription.
- Formal canonical approvals wait until an active investigation finishes, sharing
  the enqueue lock. Rejection and candidate-only retention need not mutate facts.
- Raw questions, model drafts, source bodies, native traces, databases and account
  material remain local-only. Application receipts exclude model reasoning and SDK
  stderr. Reported tokens are retained; unavailable monetary cost stays unknown.

## Storage And Read Paths

The pilot is a verified clone of the existing Workbench, not a write into the
protected original. SQLite online backup, integrity/foreign-key checks and 219
referenced object hashes established the initial rollback baseline. No credentials
were copied. This is local recovery proof, not independent/off-host deletion proof.

Existing `wb_jobs` and append-only Dossier storage hold investigations; there is no
new migration or graph database. The first explicit seed reuses the audited
**GROUNDED** export only. It is a dated repository subset, not all historical Stream
records and not new monitoring. Synthetic packets are not seeded into the pilot.

New captures are immediately readable in Stream and research search. The exact
cited clean-version endpoint checks task binding, hashes and bounded pagination;
it does not silently redirect an old citation to the latest Stream version.
Reader navigation can open existing related Library objects and return to research.
Referenced ancestor versions are included only when actually cited, labelled reused
and excluded from new-capture counts. Recovery traverses at most twelve ancestors
to the nearest retained draft; an empty interruption does not erase continuity.

## Review Repairs

- Removed the foundation's raw document-body shortcut from the investigator; clean
  source reads enforce public scope and exact version/hash checks.
- Termination cleans the owned process group even after its leader exits.
- Proposal/analysis writes and their run/audit link share one transaction; an
  injected link-write failure rolls back the business write.
- Canonical approvals cannot race the worker's unchanged-canonical-state check.
- Returning to an article preserves its outgoing, version-bound scroll position;
  opening a source on narrow screens dismisses the existing Context overlay.
- Concurrent runtime receipts reproduced a SQLite deferred read-to-write deadlock.
  Research writes now reserve a transaction before journal reads. Status, context,
  cancellation polling and material reads use read-only connections instead of
  competing for that writer. No domain schema or read DTO changed.
- Native history is checkpointed by terminal turn ID/status before reuse, without
  loading turn items or hidden reasoning. Outside-client additions/rollback,
  unbound legacy history and missing checkpoints require an explicit fresh Start;
  the existing task error explains this without exposing private runtime errors.
- On macOS an owned group can briefly return EPERM while exiting. Cancellation
  now keeps checking within its original deadline, never equates permission denial
  with absence, and still raises on persistent final-kill denial. Real child-process
  and injected transient/persistent-denial regressions cover this boundary.

## Automation And Continuation Follow-up

The user approved A1-A3: the old macOS private-source LaunchAgent is now disabled
and unloaded; its plist, daemon script and logs are preserved byte-for-byte. The
original Workbench remains unchanged. This corrects an earlier missed pre-existing
local trigger, not a timer enabled by the new pilot. The old Codex heartbeat stays
paused. The [Automation Registry](../operations/automation-registry.md) separates
actual observed state from retained definitions and unverified hosted/remote state.

After the history-checkpoint review, two real bounded turns used one native session
with distinct product IDs/audits, new tool-run bindings and terminal checkpoints.
They made seven then four business calls (including the host context-binding check),
with no URL captures, proposals, approvals or canonical changes. An earlier two-turn
check is retained as pre-review evidence, not substituted for this final check.
These are continuation acceptance tasks over retained Library evidence, not two
new scientific discoveries. No legacy native chat was unarchived.

Native usage totals are explicitly labelled `native_thread_cumulative`; do not sum
them across runs or interpret them as per-run billing. Monetary cost is unknown.
Engineering continues in the existing GetInformation project chat. Low-frequency
scheduling remains a separate approval, not an automatic consequence of the registry.

## Local Setup

Use two environments; do not install MCP's Starlette dependencies into the backend:

```sh
python3 -m venv output/discovery-app-venv
output/discovery-app-venv/bin/pip install -e '.[dev]'
python3 -m venv output/codex-discovery-venv
output/codex-discovery-venv/bin/pip install -r requirements-codex-discovery.txt
```

Create a **fresh** isolated root using `getinfo.discovery.workspace.clone_workspace`
before acceptance. The launcher refuses discovery on the protected original root.
Run with a trusted host-selected SDK interpreter; no HTTP/model argument can choose it:

```sh
GETINFO_PUBLIC_DNS_MODE=google output/discovery-app-venv/bin/python scripts/workbench.py start \
  --root artifacts/runs/2026-10-15/agent-native-discovery-v01/pilot \
  --port 5177 --codex-worker-python output/codex-discovery-venv/bin/python
```

The optional `--seed-research-bundle` explicitly imports audited GROUNDED references
once. It is not a production truth-admission shortcut. Do not also use the older
separate `--research-root` in this shared-source pilot.

The returned URL may use a different free port. Opening the App never starts an
investigation automatically. Activity's explicit Start is the model-call boundary.
Drafts provide a Markdown handoff for ChatGPT; memories do not sync across products.

## Code Map

| Boundary | Implementation |
| --- | --- |
| Verified local clone | [workspace.py](../../src/getinfo/discovery/workspace.py) |
| SDK policy and typed adapter | [codex_policy.py](../../src/getinfo/discovery/codex_policy.py), [codex_runtime.py](../../src/getinfo/discovery/codex_runtime.py) |
| Supervised worker | [runner.py](../../src/getinfo/discovery/runner.py), [worker.py](../../src/getinfo/discovery/worker.py) |
| Controlled continuation | [sessions.py](../../src/getinfo/discovery/sessions.py), [Automation Registry](../operations/automation-registry.md) |
| Shared materials and journal | [materials.py](../../src/getinfo/discovery/materials.py), [investigations.py](../../src/getinfo/discovery/investigations.py) |
| Thin stdio tools | [mcp_server.py](../../src/getinfo/discovery/mcp_server.py), [existing ResearchTools](../../src/getinfo/ai_tools/research.py) |
| Local commands and approval | [routes.py](../../src/getinfo/discovery/routes.py), [Workbench boundary](../../src/getinfo/workbench/app.py) |
| Existing-pane integration | [InvestigationPanels.tsx](../../webui/src/features/discovery/InvestigationPanels.tsx), [App.tsx](../../webui/src/app/App.tsx) |

API additions live under `/api/v1/workbench`: investigation capabilities, create,
detail, cancel, exact materials, handoff and proposal decision. Existing read-only
research endpoints remain read-only; disabled discovery never falls back to fixtures,
CPA or an acquisition refresh.

## Verification And Remaining Gates

Final frozen-code regression: **2,937 backend passes / 44 optional skips**. Isolated existing
application/tool/Agents SDK checks: **39 passed**; worker checks: **29 passed**. Frontend: **41 tests**,
TypeScript and build pass; **24 browser checks pass**. The actual frozen read API
exports also pass strict TypeScript validation without changing their prepared
databases. All 99 local guide links resolve. Explicit 46-file staging/privacy review
and Gitleaks pass. Optional skips
are not live acceptance. Real-model results are kept separate from deterministic tests.

Private pilot artifacts and receipts live under the ignored
`artifacts/runs/2026-10-15/agent-native-discovery-v01/` tree. They are not GitHub
downloads. Do not stage it, native execution directories or SDK/backend environments.

The user value gate passed for the version/evidence audit direction. This is not
approval of a formal question/fact, a source subscription or a scheduled run. Only
after repeatable manual quality should low-frequency scheduling be proposed anew.
No GPU experiment, self-modification, broad crawl, deletion or main merge is enabled.

Official implementation references: [Python SDK](https://learn.chatgpt.com/docs/codex-sdk),
[MCP policy](https://developers.openai.com/codex/mcp),
[configuration reference](https://developers.openai.com/codex/config-reference).
