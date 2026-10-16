# Current Progress

Updated: 2026-10-16. Repository is private; receiving chats need authorized access.

## Checkpoint

- **Phase:** Lean Core plus private recovered-reading intake delivered; investigation read timeout fixed. Earlier approved cleanup is complete; no new cleanup executed.
- **Branch:** `codex/lean-core-consolidation-v01`, from PR #3 `aa6b9d1`, not old main.
- **Verified implementation:** [`4803484705716223fc9a88326064a473c5b60d8a`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4803484705716223fc9a88326064a473c5b60d8a), pushed and remote-ref verified. Journal performance fix: `dfe8cb2`; earlier cleanup: `9fb5d65`. Following documentation commits are visible in the PR head.
- **PR:** [Draft #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4), stacked on [Draft #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3) → #2 → #1. No main merge.

## Delivered

- A fresh wheel/venvs/static-UI bundle starts outside the repository without Node, VPS or database server. SQL schema + 28 migrations packaged; no new migrations.
- Workbench-only API profile excludes legacy experiment/operations/control-plane routes. Explicit old tooling remains compatible; not all legacy source is proven removable.
- HTML reading no longer loads mandatory PDF/Pillow; optional extras preserve those facilities.
- Actual verified data clone retained 122 records/243 document objects; one genuine 2023 HTML article made 123. Now **151 records** after 28 explicitly private recovered-reading documents, not 151 recent news items.
- Five historical research trails, original stored companions, model analyses, old reports, canary records and recovery proofs open in the existing Reader. Ninety-two local links resolve; two absent historical attachments are labeled unavailable. Raw bytes/hashes, record provenance and epistemic limits are retained; no old conclusion becomes a fact or verified Signal.
- Full investigation reads previously took 18.82 seconds, repeatedly decoding the entire audit journal. SQL type/key filtering now returns the three saved investigations in approximately 0.12-0.29 seconds over repeated installed HTTP checks, preserving history and approval semantics.
- Reader/source/evidence navigation, saved version-bound annotation and server-restart persistence checked. Four analyses and three evidence-bound question proposals preserved; no approved formal question/thread exists in this pilot.
- Saved-draft Markdown handoff uses the existing application service. User prohibited new native sessions: executor disabled, Start returns 503, unbound continuation fails closed. **Fresh live Start/Continue NOT RUN**, not falsely passed.
- Product decisions/engineering lessons consolidated in existing recovery guides; a private short research-continuity digest explains useful mechanisms and limitations. No private question text, raw articles or DBs uploaded.
- Direct user policy/batch approval was executed: **13,051 files / 2,400,550,912 allocated bytes removed**. Sixty-five held fixtures retain their hashes. First execution stopped after 8,825 files on frozen test permissions; an explicit same-batch resume removed the remaining 4,226 and restored all 25 parent modes. Original partial failure remains in the private audit, not rewritten as success.
- Operator-only cleanup pins the actual approval/window and exact batch; full preflight, durable intents, visible-consumer checks and explicit execution/resume flags remain separate from App/AI tools. No standing permission for another batch.

## Measurements And Verification

- Initial clean runtime: **493,125,632 allocated bytes (~470.3 MiB)**; after capture/acceptance **482,784 KiB (~471.5 MiB)**, including backend, isolated SDK/native binary, UI and state.
- Initial source checkpoint (including legacy compatibility): 391 files / 7,065,344 logical bytes / 7,933,952 allocated bytes; subsequent operator code is small and not part of the active App import path. Developer frontend dependencies: 196,236 KiB, unnecessary to serve.
- At the earlier cleanup: project parent **23,949,924 → 21,617,936 KiB**, net reduction **2,387,955,712 bytes (2.22 GiB)**. Removed file allocation: **2.24 GiB**; observed volume-free gain: **2.18 GiB**, not exclusive APFS attribution. The then-measured historical parent was 20.62 GiB. Current separate installed bundle after private intake/update: **487,232 KiB (475.8 MiB)**. Local rollback/proof packets add storage, not reclamation; shared Python/OS/account state is external.
- Final recovered-reader backend: **2,999 passed /44 optional skips**, including **17 focused journal/intake tests**. Existing 3 warnings remain. Earlier post-cleanup checkpoint: 2,982/44 and 43 cleanup-safety checks; these remain historical, not new deletion acceptance.
- Separate Codex worker: **29 passed**. Fresh deterministic SDK regeneration from exact historical Git ref: **34 passed**, zero skipped/provider/native sessions. Earlier wrong-interpreter skips remain failed diagnostics.
- Frontend **43 passed**, TypeScript/build pass; browser **24 passed** at four widths. Actual recovery guide -> trail -> stored source -> reload checked without a new tab; 1440/390 screenshots show no page overflow. Existing missing favicon 404 only.
- Original protected and pilot DB hashes remain unchanged. The installed reading DB intentionally gained 28 documents; its verified rollback clone, canonical research-state hash and existing annotation are preserved. Native execution and scheduling remain disabled. The earlier cleanup's absent-path/restored-mode/65-held-hash proofs remain separate.
- Changed-guide local links, explicit source staging allowlist and Gitleaks pass. Frozen contracts, Figma, active registries, schema and Automation Registry unchanged.

## Limits / Next

1. The [approved batch is complete](../operations/disposable-test-execution-v0.1.md). Do not extend/reuse that approval. Unique backups/private state and dirty worktrees still need independent recovery/preservation plus separate approval before reclamation.
2. Read the five trails in the installed Reader, then choose which historic question/source deserves further review. Continue the existing version/evidence audit from saved drafts; no new native session, scheduling, cloud/GPU work or canonical promotion is authorized.
3. The earlier real-model pilot remains documented, but the new runtime intentionally validates safe handoff only. Current work does not resolve Collector V0.2's authorship/access gaps or make the entire historical system production-complete.
4. Unrelated pre-existing `src/getinformation_codex.egg-info/`, local environments, DBs, source bodies, private digests, traces and proof packets stay uncommitted.
5. New test-output readiness is HOLD: 4,641 conditional files /99.12 MiB; exact regeneration and fresh approval are missing, so execution-ready/approved/reclaimed bytes remain zero. Private manifests are local, not an executable continuation of the completed batch.

## Read Next

Historical-document checkpoint, 2026-10-16: [attempts and lessons](../history/getinformation-attempts-and-lessons.md) consolidates bounded source-reviewed history on `codex/historical-knowledge-consolidation-v01`. HISTORICAL / NON-NORMATIVE, optional reference only; no product capability or implementation checkpoint changed.

- [Recovered reading: private intake, source/evidence navigation, timeout fix and new cleanup HOLD](recovered-reading-v0.1.md)
- [Actual cleanup, volume/project deltas and explicit failure recovery](../operations/disposable-test-execution-v0.1.md)
- [Lean runtime, actual outcomes, footprint and retirement boundaries](lean-core-v0.1.md)
- [Product decision evolution and engineering playbooks](legacy-recovery/architecture-decisions.md)
- [Historical research summaries and private reading locations](legacy-recovery/research-sample-v0.2.md)
- [Automation Registry](../operations/automation-registry.md), [detailed handoff](getinformation-chat-handoff.md), [source index](getinformation-source-index.md)
