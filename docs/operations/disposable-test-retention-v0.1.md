# Disposable Test State: Proposed Exception

Status: **PROPOSED, NOT APPROVED**. No deletion command is added. The existing
[runtime retention policy](runtime-retention.md) and protected classes are unchanged.

## Why This Exception

A database produced by a fully replayed test is not necessarily a unique user
database. Requiring a production Azure restore for every synthetic SQLite fixture
does not improve recovery of that fixture. Conversely, a filename, test-like path,
small size, old age or schema alone cannot establish disposability.

An opt-in review must establish ALL of the following: exact test origin/scope;
fixed-ref successful behavioral regeneration; reviewed non-production content;
absence of product consumers; an unchanged per-file hash/stat manifest; retained
small negative/failure evidence; no live writer; no symlink or shared hardlink.
Historical replay proves behavior, not byte-identical timestamps/random IDs.

This exception never includes original/private research, runtime user state,
authentication, unique downloaded originals, backups, dirty worktrees or model
failure traces with unrecovered evidence. Those still require independent restore
proof. No protected production file is silently reclassified.

## Exact Proposed Batch

Rechecked 2026-10-15 using the existing 2026-10-13 manifest and successful replay
receipts at `bbc720721fd02acaaa460fbbcb899a29b8d1fbb4`. All candidate file hashes,
sizes and modification times still match. The SDK replay was rerun from a temporary
Git archive at that exact revision: 34 passed, zero skips/provider calls/native
sessions. XML outcomes, counts, exact candidate test nodes, generated scope names
and matching backend/SDK revisions are checked, not just receipt flags. Twelve
T1 scopes lack an exact passing-node match and are excluded. This is not a fresh
model or production run.

| Action | Individually Listed Root Scope | Files | Allocated Bytes |
| --- | --- | ---: | ---: |
| LC-T1 | `output/application-foundation-final-pytest/` | 12,966 | 2,234,261,504 |
| LC-T2 | `output/pytest-research-regression-oct08/` | 41 | 63,426,560 |
| LC-T3 | `output/pytest-cpa-checkpoint-oct08/` | 12 | 28,110,848 |
| LC-T4 | `output/pytest-cpa-sse-final-oct08/` | 12 | 28,110,848 |
| LC-T5 | `output/pytest-cpa-sse-green-oct08/` | 12 | 28,110,848 |
| LC-T6 | `output/pytest-research-reads-oct08/` | 8 | 18,530,304 |

Total: **13,051 files / 2,400,550,912 allocated bytes (2.24 GiB)**. This explicitly
expands the earlier 467 MiB proposal to regenerable test databases/configuration,
not production databases. Original classes remain in the review packet so the
change is reviewable. Thirty-five tiny negative DB fixtures remain in place;
their small literal recovery copy, 30 additional files in the 12 unresolved scopes
(2,752,512 allocated bytes), the 503 regression and outside failure roots also
remain. The prior secret filename, 49 opaque directories and 2,188 links
remain excluded; parent directories are not deletion targets.

Private exact packet: `artifacts/recovery/lean-core-v01/disposable-current/`:
`approval.md`, `summary.json`, `batch.json`. Batch SHA:
`329374ec22b8c8a0e2e611f464758427b845bab7438f9c0a02ab3588d8988ae8`.
Each action records its exact path, ID, inode/device, hash, mtime, allocation,
original class and regenerated scope. Proof file hashes are bound in the batch;
fresh SDK proof is under `sdk-replay-verified/`. Earlier incomplete packets remain
superseded local diagnostics, not approvals.

Risk: low loss-of-unique-content risk under these checks; nonzero dependency and
race risk remains. No tracked runtime/config consumer of these six generated
roots was found; unknown personal external scripts cannot be ruled out.
APFS clones/snapshots mean allocated bytes are not guaranteed exclusive free bytes.

## Required Approval And Execution Boundary

Approval must explicitly cover BOTH this proposed exception and the exact batch.
Before any future execution, stop relevant writers, rerun all file/hash/consumer
checks, bind a <=2-hour user approval receipt to the final unchanged batch and
provide a separate explicit execution step. Changed files invalidate approval;
there is no wildcard/root deletion or inherited mock approval.

The [review script](../../scripts/review_disposable_tests.py) only reads files and
writes a private review packet. Its validator has negative tests for stale hashes,
out-of-scope paths, links, shared hardlinks and missing replay. It is not an executor
and is not exposed to the App or AI tools. **Actual reclaimed bytes: 0.**
