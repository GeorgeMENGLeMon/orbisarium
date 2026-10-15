# Current Progress

Updated: 2026-10-15. [Repository](https://github.com/GeorgeMENGLeMon/my-information-research-lab) is private.

## Checkpoint

- **Phase:** bounded manual discovery, controlled continuation and explicit execution ownership in the existing Workbench.
- **Working branch:** `codex/agent-native-discovery-v01`, based on verified storage/recovery implementation, not old `main`.
- **Verified implementation:** [`f58443a244f76b9f8018ba0248d11347dbf4b42b`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/f58443a244f76b9f8018ba0248d11347dbf4b42b), pushed and remote-ref verified. Following documentation commits are visible in the PR head.
- **PR:** [Draft #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3); parent [PR #2](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/2), itself stacked on [PR #1](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/1). No main merge.

## Completed

- Frozen identity/temporal facts, evidence, questions/threads and UI read contracts remain unchanged. GROUNDED and SYNTHETIC records remain separate.
- Existing Stream, Library grouped search, snapshots, local neighborhoods, evidence, annotations and Collector infrastructure are reused.
- An isolated official Codex Python worker uses 23 noncanonical application tools through MCP. Existing ChatGPT auth only; no silent CPA/API-key fallback.
- Durable goals, public source versions, exact quotations, draft analyses, proposals, continuation, cancellation and local session-protected review use existing storage/services.
- Approved minimal Activity/Reader/Context interactions are implemented without a visual redesign; no additional navigation/pane dimensions.
- Three genuine runs completed: initial, continuation and post-restart recovery. The continuation narrowed an initial novelty idea; recovery checked three quotes in two retained versions without new captures. The user selected version/evidence auditing as worth continuing.
- Verified local backup/restore: SQLite integrity/foreign keys and 219 referenced objects. Protected original Workbench hash unchanged; this is not independent/off-host deletion proof.
- Review fixes cover private raw-body access, child-process cleanup, atomic proposal/run links, cited ancestor navigation, approval concurrency and narrow-screen/scroll behavior.
- A1 retired the pre-existing macOS `com.getinformation.private-sources` trigger: disabled/unloaded, with plist/script/log hashes unchanged. A3 records actual ownership/states in the [Automation Registry](../operations/automation-registry.md); old Codex heartbeat remains paused.
- A2 Continue reuses only a compatible, journal-bound native session, with separate product run/audit, fresh tool binding and history checkpoints. Unbound legacy history requires an explicit fresh Start, never silent chat creation.

## Verification

- Final frozen-code backend: **2,937 passed / 44 optional skips**. Skipped SDK boundary tests are exercised in the separate worker environment, not counted as backend passes.
- Existing application/tool/Agents SDK deterministic regressions: **39 passed**, no CPA provider call. Separate Codex worker: **29 passed**.
- Frontend: **41 passed**; TypeScript/build pass. Browser regression: **24 passed**, plus live desktop/narrow source-navigation checks.
- Frozen actual API exports pass strict TypeScript validation; prepared databases unchanged. Source versions/evidence navigation also checked in the live local App.
- Real interruption retained parent results. Two contention failures were reproduced/fixed; final recovery succeeded with 15 calls, three exact quotes/five resolved source pointers and unchanged canonical facts. Failures remain separate.
- Final real continuation check: one native ID, two product runs/audits, fresh MCP bindings and terminal checkpoints; **7 then 4 calls**, zero captures/proposals/approvals/canonical mutations. External-history/legacy rejection and Darwin cancellation fixes passed review and regression.
- 99 local documentation links pass. Explicit 46-text-file staging review and Gitleaks pass; frozen contracts/design packet and original Workbench hash unchanged. Superseded mid-edit/failed test receipts remain local, not relabelled as passes.

## Limits And Blockers

- Manual isolated pilot only, not continuous monitoring or complete Library coverage. No new timers, broad crawl, experiments, graph DB, cloud resource, self-modification or main merge. A1 corrects a previously missed, pre-existing active local trigger; no blanket claim about remote scheduler state.
- Native deny/config/catalog/canary checks are bounded runtime evidence, not a formal proof against every behavior of the pinned SDK/account environment.
- Tool/time limits are not a monetary cap. Reported usage can be large; unattested cost remains unknown. CPA remains a separate provider path.
- Native thread counters are cumulative, not additive per-run billing. Archived/active/missing sessions, mismatched scopes, unexpected native history and stale parent branches fail closed; explicit fresh Start is needed when compatibility cannot be established.
- Raw questions, drafts, source bodies, native traces, databases, environments and account material remain local-only.
- Collector V0.2 remains PARTIAL 4/5: exact newer-paper authorship and blocked sources still need work. Metadata/access errors are not full text or inactivity.
- Storage cleanup remains unapproved; execution-ready/reclaimed bytes are zero. Independent recovery target and explicit action approval remain required. No historical claims imported.

## Next

Continue the user-selected version/evidence audit manually through the latest compatible run;
historical source-coverage/run manifests remain unverified. Low-frequency scheduling
requires a separately approved owner, scope, budget and first-run receipt; the new
registry alone enables nothing. Unbound/archived legacy native sessions require an
explicit fresh Start with product handoff, not automatic unarchive or fallback.

## Read Next

- [Agent-native implementation, setup, security and acceptance](agent-native-discovery-v0.1.md).
- [Detailed handoff](getinformation-chat-handoff.md) and [source index](getinformation-source-index.md).
- [Approved implementation scope](../superpowers/plans/2026-10-15-agent-native-discovery-v01.md).
- [Collector V0.2 and remaining gaps](openai-source-expansion-v0.2.md), [Library integration](library-integration-v0.1.md), [Application/AI Tool foundation](application-tool-foundation-v0.1/README.md).
- [Exact cleanup readiness](../operations/test-output-cleanup-readiness-v0.2.md) and [private recovery/public-safe summaries](legacy-recovery/research-sample-v0.2.md).

Other ChatGPT conversations need authorized GitHub access and this feature ref,
not default `main`. A push does not grant private-repository access.
