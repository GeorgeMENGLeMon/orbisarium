# Test Output Cleanup Readiness V0.2

Reviewed: 2026-10-13. **Nothing deleted; actual reclaimed space: 0 bytes.**
The existing retention classes, planner, approval and execution gates are unchanged.
This corrects V0.1's broad "regenerable" label into exact policy decisions.

## Approval Table

Paths are relative to this repository. Each review set is a fixed list of actual
24-hex executor action IDs and exact absolute files in the local packet. The set
name itself is **not** an executor ID and does not authorize parent-directory removal.

| Review Set | Exact Root / File Scope | Delete Candidate Files | Allocated Bytes | Recovery / Regeneration Proof | Risk And Required Approval |
| --- | --- | ---: | ---: | --- | --- |
| `T1-delete-f19be7bc4069` | `output/application-foundation-final-pytest/`; only 6,294 individually listed ephemeral or verified-duplicate files | 6,294 | 323,854,336 | All 1,419 old T1 scopes recreated at `bbc7207`; 2,878 backend tests pass | Low content-loss risk after recovery; full-runtime V2 restore/target proof missing; exact IDs, final SHA, <=2h user approval and second execute required |
| `T2-delete-eb0f4934c256` | `output/pytest-research-regression-oct08/`; 37 listed files; four representatives retained | 37 | 63,410,176 | 27/27 old scopes recreated, application tests and API fixtures | Same missing recovery/approval gates; no wholesale directory cleanup |
| `T3-delete-0a86ed02a986` | `output/pytest-cpa-checkpoint-oct08/`; 12 listed files | 12 | 28,110,848 | 12/12 scopes recreated in the deterministic SDK environment | ScriptedModel fixtures, not live CPA acceptance; same recovery/approval gates |
| `T4-delete-d23bab0deadc` | `output/pytest-cpa-sse-final-oct08/`; 12 listed files | 12 | 28,110,848 | 12/12 scopes recreated; deterministic SSE/continuation checks | Same gates; separate red/failure output roots remain untouched |
| `T5-delete-2d6edf54e094` | `output/pytest-cpa-sse-green-oct08/`; 12 listed files | 12 | 28,110,848 | 12/12 scopes recreated; no provider calls | Same gates; byte equality of all historical outputs is not claimed |
| `T6-delete-de49864dd9d8` | `output/pytest-research-reads-oct08/`; eight listed files | 8 | 18,530,304 | 4/4 scopes recreated; grounded/synthetic read API fixtures | Same gates; real Workbench DB is excluded |

Total policy-eligible subset: **6,375 files / 490,127,360 allocated bytes
(467.42 MiB)**. **Execution-ready: 0 bytes.** Regeneration alone is not permission.
The 2.24 GiB candidate inventory is not a 2.24 GiB approved deletion.

T1's remaining decisions: `keep_online` 1,679 files / 1,860,919,296 bytes;
`quarantine` 5,053 files / 52,240,384 bytes; `archive` five files / 143,360 bytes.
No deletion approval is requested for these. In particular, test origin does not
override `runtime_state`, `immutable_evidence` or `active_research` protection.
T2 also retains four 4 KiB representatives. The six roots exclude 49 opaque
directories, one secret filename and 2,188 links; none is traversed or hashed.

## Exact Local Review Packet

Under `artifacts/recovery/storage-legacy-v02/` (ignored, owner-only):

- `cleanup-approval-table.md`: readable table and exact dependencies.
- `cleanup-approval-table.csv`: **13,116** per-file rows including actual action
  ID, absolute path, allocation, content SHA, risk, dependencies and approval rule.
- `T1-review-set.json` through `T6-review-set.json`: exact candidate files and
  executor IDs, bound to the scoped plan/manifest; no `--all` approval.
- `cleanup-manifest.json`, `cleanup-plan.json`, `cleanup-actions.json`:
  unchanged planner output and hash-bound file evidence.
- `regression-preservation/`: small failure evidence and reproduction entrypoints.
- `replay-backend-receipt.json`, `replay-sdk-receipt.json`, JUnit/log files:
  actual fixed-ref behavior replay and per-group coverage.

Scoped manifest SHA:
`1de6a587461351ee592d7404fadb28827862a9d90f579d978695d1a85656a7bd`.
Scoped plan SHA:
`6fa40f0dcdc54f6bf0767255cc9df4927fc6406bcefe73fdf2acd84c2acdb632`.
These cover only the explicit six-group non-secret file allowlist, **not a
complete full-runtime recovery point**. They cannot alone satisfy the executor.

## Unique Evidence, Dependencies And Limits

Every candidate has a stable SHA and allocation measurement. The files arise from
test scopes; current tracked test code regenerates the corresponding behavior.
No production references to these output-root paths were found in tracked code
or configuration; the audit documents are the only references. This is not a
claim that arbitrary external personal scripts could not reference them.

Of 1,033 `.sqlite`/`.db` files, 998 pass read-only `quick_check`; 35 tiny 5–22-byte
files are deliberately mocked database placeholders. Their literal bytes and
hashes are preserved as small regression evidence, not labelled corrupt production
databases. The all-models-503 trace is retained as a blocked, zero-completion
regression. The moved HotpotQA copy is a test-created relocation/tamper case using
a FakeDriver, not independent real-model research.

Mock `proof.json` and `approval.json` files inside old tests are not valid proofs
or approvals for this cleanup. Important SSE red/failure roots outside T1–T6,
old dirty worktrees, runtime DBs, private backups and the current Workbench remain
protected. Small preserved evidence adds storage; it is not reported as reclaimed.

The optional SDK environment cannot run backend API tests: an initial mixed
environment run failed collection because its Starlette dependency was not
compatible with the backend FastAPI. The failure log is preserved. Replaying API
tests in the existing backend runtime and SDK tests in their isolated runtime
passed; no application dependencies were changed to hide that issue.

Allocation uses `st_blocks`, excludes directory metadata, and counts hardlinks once.
APFS clones/snapshots mean these are estimates, not guaranteed exclusive freed
bytes. Replay verifies behavior at a fixed ref; timestamps/random IDs need not be
byte-identical. No access-time assumption or age-based deletion is used.

## Explicit Approval Needed

First identify and approve writing a fresh complete recovery point to a sufficiently
large independent/off-host or expanded-volume target. The detected internal
Recovery mount has not been proved to satisfy that requirement. Produce the V2
bundle, full extraction, hashes and SQLite integrity proof; PostgreSQL restore is
required for production state, not these non-production fixture-only tests.

Then refresh the manifest/plan and request approval for the exact unchanged
candidate file IDs, final hashes and <=2h receipt. If files or classifications
change, review again. Stop writers and use the existing second explicit execution
flag only after all gates pass. **No receipt or execution was created this round.**

No protected-class exception is requested. Until a valid target/proof exists,
the answer to "can it be safely deleted now?" is **no**, despite the concrete
467.42 MiB proposal. The full retained T1 database material is not part of the
deletion request.

[Retention safety contract](runtime-retention.md) remains authoritative.
[Recovered research](../context/legacy-recovery/research-sample-v0.2.md) is the
user-visible knowledge outcome, separate from the approval-dependent space outcome.
