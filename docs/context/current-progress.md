# Current Progress

Updated: 2026-10-16. Repository is private; receiving chats need authorized access.

## Checkpoint

- **Phase:** Lean Core M1/M2 delivered; the approved M3 disposable-test batch is physically reclaimed. Unique historical/private state remains protected.
- **Branch:** `codex/lean-core-consolidation-v01`, from PR #3 `aa6b9d1`, not old main.
- **Verified implementation:** [`9fb5d65e09c71a459e04aee44b5ceb87792de520`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/9fb5d65e09c71a459e04aee44b5ceb87792de520), pushed and remote-ref verified. Earlier Lean runtime: `44cd4ee`. Following documentation commits are visible in the PR head.
- **PR:** [Draft #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4), stacked on [Draft #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3) → #2 → #1. No main merge.

## Delivered

- A fresh wheel/venvs/static-UI bundle starts outside the repository without Node, VPS or database server. SQL schema + 28 migrations packaged; no new migrations.
- Workbench-only API profile excludes legacy experiment/operations/control-plane routes. Explicit old tooling remains compatible; not all legacy source is proven removable.
- HTML reading no longer loads mandatory PDF/Pillow; optional extras preserve those facilities.
- Actual verified data clone: 122 retained records/243 document objects. One genuine HTML capture added a 2023 article (123 records), with correct publication/capture dates.
- Reader/source/evidence navigation, saved version-bound annotation and server-restart persistence checked. Four analyses and three evidence-bound question proposals preserved; no approved formal question/thread exists in this pilot.
- Saved-draft Markdown handoff uses the existing application service. User prohibited new native sessions: executor disabled, Start returns 503, unbound continuation fails closed. **Fresh live Start/Continue NOT RUN**, not falsely passed.
- Product decisions/engineering lessons consolidated in existing recovery guides; a private short research-continuity digest explains useful mechanisms and limitations. No private question text, raw articles or DBs uploaded.
- Direct user policy/batch approval was executed: **13,051 files / 2,400,550,912 allocated bytes removed**. Sixty-five held fixtures retain their hashes. First execution stopped after 8,825 files on frozen test permissions; an explicit same-batch resume removed the remaining 4,226 and restored all 25 parent modes. Original partial failure remains in the private audit, not rewritten as success.
- Operator-only cleanup pins the actual approval/window and exact batch; full preflight, durable intents, visible-consumer checks and explicit execution/resume flags remain separate from App/AI tools. No standing permission for another batch.

## Measurements And Verification

- Initial clean runtime: **493,125,632 allocated bytes (~470.3 MiB)**; after capture/acceptance **482,784 KiB (~471.5 MiB)**, including backend, isolated SDK/native binary, UI and state.
- Initial source checkpoint (including legacy compatibility): 391 files / 7,065,344 logical bytes / 7,933,952 allocated bytes; subsequent operator code is small and not part of the active App import path. Developer frontend dependencies: 196,236 KiB, unnecessary to serve.
- At cleanup: project parent **23,949,924 → 21,617,936 KiB**, net reduction **2,387,955,712 bytes (2.22 GiB)**. Removed file allocation: **2.24 GiB**; whole-operation observed volume free-space gain: **2.18 GiB**, not exclusive APFS attribution. Separate active runtime remains approximately 471.5 MiB; historical/development parent remains 20.62 GiB. Shared base Python/OS/account state is external, not silently zero.
- Final frozen-code post-cleanup backend: **2,982 passed /44 optional skips**; **43 focused safety checks passed**. Existing 3 warnings remain. Earlier 2,952/2,978/2,981 checkpoints are historical, not substituted for this final run.
- Separate Codex worker: **29 passed**. Fresh deterministic SDK regeneration from exact historical Git ref: **34 passed**, zero skipped/provider/native sessions. Earlier wrong-interpreter skips remain failed diagnostics.
- Frontend **41 passed**, TypeScript/build pass; browser **24 passed** at four widths. Live 1440/390 screenshots: no page overflow; existing missing favicon 404 only.
- Original, lean and pilot Workbench DB hashes match pre-cleanup values. All approved paths independently confirmed absent; 25 restored modes and 65 preserved hashes verified. App retains 123 records; native execution and scheduling remain disabled. Canonical facts are unchanged.
- Changed-guide local links, explicit source staging allowlist and Gitleaks pass. Frozen contracts, Figma, active registries, schema and Automation Registry unchanged.

## Limits / Next

1. The [approved batch is complete](../operations/disposable-test-execution-v0.1.md). Do not extend/reuse that approval. Unique backups/private state and dirty worktrees still need independent recovery/preservation plus separate approval before reclamation.
2. Use the clean Reader and private handoff to continue the already-selected version/evidence audit. No new native session, scheduling, cloud/GPU work or canonical promotion is authorized by this checkpoint.
3. The earlier real-model pilot remains documented, but the new runtime intentionally validates safe handoff only. Current work does not resolve Collector V0.2's authorship/access gaps or make the entire historical system production-complete.
4. Unrelated pre-existing `src/getinformation_codex.egg-info/`, local environments, DBs, source bodies, private digests, traces and proof packets stay uncommitted.

## Read Next

- [Actual cleanup, volume/project deltas and explicit failure recovery](../operations/disposable-test-execution-v0.1.md)
- [Lean runtime, actual outcomes, footprint and retirement boundaries](lean-core-v0.1.md)
- [Product decision evolution and engineering playbooks](legacy-recovery/architecture-decisions.md)
- [Historical research summaries and private reading locations](legacy-recovery/research-sample-v0.2.md)
- [Automation Registry](../operations/automation-registry.md), [detailed handoff](getinformation-chat-handoff.md), [source index](getinformation-source-index.md)
