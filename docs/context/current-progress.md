# Current Progress

Updated: 2026-10-15. Repository is private; receiving chats need authorized access.

## Checkpoint

- **Phase:** Lean Core M1/M2 delivered; M3 physical reclamation awaits approval.
- **Branch:** `codex/lean-core-consolidation-v01`, from PR #3 `aa6b9d1`, not old main.
- **Verified implementation:** [`16e784033b3f782a993ef01ccf9dda2d43a1578a`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/16e784033b3f782a993ef01ccf9dda2d43a1578a), pushed and remote-ref verified. Runtime commit: `44cd4ee`. Following documentation commits are visible in the PR head.
- **PR:** [Draft #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4), stacked on [Draft #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3) → #2 → #1. No main merge.

## Delivered

- A fresh wheel/venvs/static-UI bundle starts outside the repository without Node, VPS or database server. SQL schema + 28 migrations packaged; no new migrations.
- Workbench-only API profile excludes legacy experiment/operations/control-plane routes. Explicit old tooling remains compatible; not all legacy source is proven removable.
- HTML reading no longer loads mandatory PDF/Pillow; optional extras preserve those facilities.
- Actual verified data clone: 122 retained records/243 document objects. One genuine HTML capture added a 2023 article (123 records), with correct publication/capture dates.
- Reader/source/evidence navigation, saved version-bound annotation and server-restart persistence checked. Four analyses and three evidence-bound question proposals preserved; no approved formal question/thread exists in this pilot.
- Saved-draft Markdown handoff uses the existing application service. User prohibited new native sessions: executor disabled, Start returns 503, unbound continuation fails closed. **Fresh live Start/Continue NOT RUN**, not falsely passed.
- Product decisions/engineering lessons consolidated in existing recovery guides; a private short research-continuity digest explains useful mechanisms and limitations. No private question text, raw articles or DBs uploaded.
- T1-T6 exact cleanup proposal: **13,051 files / 2,400,550,912 allocated bytes**. Fourteen validator cases cover replay revisions/XML/counts/nodes, stale hashes, roots and links. Thirty ambiguous files plus negative DB samples remain held. Proposed policy is unapproved; review has no deletion mode.

## Measurements And Verification

- Initial clean runtime: **493,125,632 allocated bytes (~470.3 MiB)**; after capture/acceptance **482,784 KiB (~471.5 MiB)**, including backend, isolated SDK/native binary, UI and state.
- All tracked backend source (including legacy compatibility): 391 files / 7,065,344 logical bytes / 7,933,952 allocated bytes. Developer frontend dependencies: 196,236 KiB, unnecessary to serve.
- Project parent: 23,920,412 → 23,941,976 KiB at final measurement. Separate runtime is additional storage. **Old-data reclaimed: 0 bytes.** Base Python/OS and pre-existing account/native history are external shared dependencies, not silently counted as zero.
- Runtime full backend checkpoint: **2,952 passed /44 optional skips**. After proof-review corrections: final scoped regression **48 passed /2 optional skips**, including 14 disposal-validator cases. Existing 3 warnings remain.
- Separate Codex worker: **29 passed**. Fresh deterministic SDK regeneration from exact historical Git ref: **34 passed**, zero skipped/provider/native sessions. Earlier wrong-interpreter skips remain failed diagnostics.
- Frontend **41 passed**, TypeScript/build pass; browser **24 passed** at four widths. Live 1440/390 screenshots: no page overflow; existing missing favicon 404 only.
- Original protected Workbench SHA unchanged. Pilot/clean-copy canonical fact/question/revision/thread/signal hashes match. Clean backend and worker dependency checks pass.
- 110 local documentation links, explicit source staging allowlist and Gitleaks pass. Frozen contracts, Figma, active registries, schema and Automation Registry unchanged.

## Limits / Next

1. Review the [proposed policy + exact batch](../operations/disposable-test-retention-v0.1.md). Approval must bind the final file hashes and short execution window; no deletion before explicit policy/batch approval and separate execution. Unique backups/private state still need independent recovery.
2. Use the clean Reader and private handoff to continue the already-selected version/evidence audit. No new native session, scheduling, cloud/GPU work or canonical promotion is authorized by this checkpoint.
3. The earlier real-model pilot remains documented, but the new runtime intentionally validates safe handoff only. Current work does not resolve Collector V0.2's authorship/access gaps or make the entire historical system production-complete.
4. Unrelated pre-existing `src/getinformation_codex.egg-info/`, local environments, DBs, source bodies, private digests, traces and proof packets stay uncommitted.

## Read Next

- [Lean runtime, actual outcomes, footprint and retirement boundaries](lean-core-v0.1.md)
- [Product decision evolution and engineering playbooks](legacy-recovery/architecture-decisions.md)
- [Historical research summaries and private reading locations](legacy-recovery/research-sample-v0.2.md)
- [Automation Registry](../operations/automation-registry.md), [detailed handoff](getinformation-chat-handoff.md), [source index](getinformation-source-index.md)
