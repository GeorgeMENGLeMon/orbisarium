# Automation Registry

Observed: **2026-10-15, 18:28 Asia/Shanghai**. This is the small operational
inventory, **not a scheduler or permission grant**. No replacement timer is enabled.
Private run IDs, questions, account identifiers and machine paths belong in the
ignored local receipt, not this document. Config timestamps are not run receipts.

## Ownership

| Logical ID / overlap group | Single execution owner | Target | Mode / approval |
| --- | --- | --- | --- |
| `source-monitoring` | GetInformation collectors | Local public-source store | Manual; recurring collection needs separate user approval |
| `research-intelligence` | GetInformation investigator via Codex SDK | Compatible research line; independent product run per turn | Manual Start/Continue; noncanonical tools only; proposal review stays explicit |
| `engineering` | Existing project Codex chat | GetInformation Research Workbench | Manual development; no autonomous main merge |
| `learning-discussion` | Existing ChatGPT chat | personal research intelligence workstation | On demand; explicit Markdown/GitHub handoff, no assumed shared memory |
| `legacy-pipelines` | No new execution owner assigned | Retained historical definitions | Not eligible for automatic reactivation |

One periodic responsibility may have only one approved active execution owner.
The engineering chat does not replace product task history; a native SDK thread
is execution metadata, not the research record or a second scheduler.

## Actual Mechanisms

| Mechanism / actual ID | Authoritative configuration | Cadence | Observed state | Last receipt / result location |
| --- | --- | --- | --- | --- |
| macOS LaunchAgent `com.getinformation.private-sources` | `~/Library/LaunchAgents/com.getinformation.private-sources.plist` plus launchd disabled override | Retained definition: 4 hours + RunAtLoad | **Disabled and unloaded under A1**; idle before retirement | Disable and bootout both exit 0; service lookup now absent (113); plist/script/stdout/stderr hashes unchanged. Earlier ten launches, last exit 1, are not successful captures |
| Codex heartbeat `continue-getinformation-e2e-acceptance` | `$CODEX_HOME/automations/continue-getinformation-e2e-acceptance/automation.toml` | Retained definition: 15 minutes | **PAUSED / stale scope**; unchanged by this pass | Latest run unknown; old production/experiment/deployment prompt must not be re-enabled |
| Workbench investigations (`manual`, no automation task ID) | Host-selected local launcher, `wb_jobs`, append-only research journal | None | Explicit Start/Continue only; one active worker | Per-run `host_finished`, completion, tool and session-binding receipts; private briefs under the selected local root's `artifacts/discovery/<run-id>/` |
| Legacy systemd definitions (21 logical entries, 17 timer labels) | [config/schedules.yaml](../../config/schedules.yaml) | Mixed retained definitions | **Definitions only; remote service state not queried** | No new remote run proof; do not infer disabled/enabled status from this file |
| Hosted ChatGPT Watch (task ID unknown) | Hosted Scheduled view, not exposed by current tools | Unknown | **Unverified**, not changed; conversation visibility is not task visibility | A dated conversation report is visible; no canonical scheduler receipt available |

Other local AIC automations are outside these overlap groups and were not modified.
The targeted local inspection found no user crontab; this does not audit every
system daemon, remote machine or hosted account.

## Continuation Rules

- Only an explicit `previousRunId` may select a native session. Account fingerprint,
  local workspace/owner, grounded dataset seed, model, instruction/policy and tool
  schemas must match. Neither the model nor HTTP caller supplies a native ID.
- Each turn has a new product run, fresh audit, budgets and run-scoped MCP process.
  Config, catalog, runtime acknowledgement and the actual tool-returned run ID are
  checked again before model execution. Old context is not evidence of a new read
  or an approval. No canonical capability is added.
- Unbound legacy native history is not guessed: Continue fails and requires an
  explicit fresh Start. Changed scope, archived/missing/active native sessions,
  missing terminal checkpoints and stale branches fail closed. A failed resume
  never silently starts another chat or unarchives history. Durable prior drafts
  remain readable and can be explicitly supplied to a new investigation.
- Ordered native turn IDs/status are checkpointed without loading turn items or
  hidden reasoning. External additions, rollbacks or changed terminal status are
  rejected before reuse. The bounded checkpoint supports at most 200 turns;
  exceeding this requires an explicit fresh investigation with product handoff.
- An interruption without a native session may traverse at most twelve ancestors.
  Native history already advanced by another child requires continuing its latest
  run, not resuming a stale parent. Product drafts and source versions remain owned
  by GetInformation regardless of native history availability.

## Before Any Low-frequency Schedule

1. Finish repeatable manual value/quality validation, including continuation and
   cancellation. State actual token usage; unknown cost is not zero or a money cap.
   Native cumulative thread counters must not be summed across continuation runs.
2. Specify one logical owner, platform/task ID, target, narrow scope, cadence,
   call/time/capture budgets, failure/overlap policy and result location.
3. Obtain explicit user approval; never restore old definitions as a substitute.
4. Use the platform's scheduling API, verify its enabled state and first actual
   run receipt, then update this same registry. Notify only for meaningful change,
   completion, failure or required user input unless periodic updates are requested.

Current local A1 preservation and A2 live-test receipts remain under ignored
`artifacts/runs/2026-10-15/automation-thread-audit-v01/`. These are local audit
artifacts, not GitHub downloads. No private research payload is reproduced here.

Implementation: [session selector](../../src/getinfo/discovery/sessions.py),
[runtime gates](../../src/getinfo/discovery/codex_runtime.py),
[worker](../../src/getinfo/discovery/worker.py).
Official session semantics: [Codex App Server](https://learn.chatgpt.com/docs/app-server#start-or-resume-a-thread).

## Geo source monitoring · 2026-12-22

Geo uses the external daily task as its only periodic owner for this deployment.
It invokes the explicit collector command documented in docs/GEO.md. There is no
application timer or legacy pipeline activation. Configuration is not a receipt
of a successful run. Keep runtime IDs, snapshots and run receipts out of Git.
