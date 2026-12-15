# Approved Disposable Test Cleanup: Execution Result

Executed 2026-10-15, Asia/Shanghai. **The exact approved batch is complete.**
This is physical deletion of regenerated test files, not an archive move.

## Outcome

| Measurement | Result |
| --- | ---: |
| Approved / independently confirmed absent | **13,051 / 13,051 files** |
| Removed file allocation | **2,400,550,912 bytes (2.24 GiB)** |
| Net project-parent allocated reduction over both phases | **2,387,955,712 bytes (2.22 GiB)** |
| Observed volume free-space increase over the whole operation | **2,341,208,064 bytes (2.18 GiB)** |
| Project-parent allocated size, before / after | 23,949,924 / 21,617,936 KiB |
| Remaining project-parent footprint | 20.62 GiB |
| Preserved negative / unresolved fixtures | **35 + 30**, all hashes unchanged |
| Directories removed | **0** |

File allocation, project allocation and OS volume availability are different
metrics. Audit journals/new code/logs consume space; APFS sharing/snapshots and
background activity affect volume availability. The observed delta is not an
exclusive-block attribution or a promise that all historical data is disposable.
The two immediate execution-window volume deltas total 2,417,623,040 bytes; the
more conservative whole-operation increase is shown above.

## Approval And Execution History

The direct user reply approved the [policy and exact batch](disposable-test-retention-v0.1.md):
`329374ec22b8c8a0e2e611f464758427b845bab7438f9c0a02ab3588d8988ae8`.
The private receipt was recorded at 23:18:19 with a two-hour expiry. The operator
code pins this actual approval event/window and hashes, rather than treating an
arbitrary JSON declaration as new authority. No new batch or silent timer was used.

1. At 23:41:35-23:41:50 the first execution removed **8,825 files /
   1,354,031,104 allocated bytes**, then stopped on a deliberately read-only
   generated test benchmark parent. Its receipt remains `partial_failure`, not
   rewritten as a pass.
2. Exact journal/prefix and remaining-file reconciliation found **4,226 files /
   1,046,519,808 bytes** still matching the same immutable batch. Twenty-five owned,
   flag-free `0550` test parent directories prevented unlinking. The explicit resume
   temporarily enabled only their owner-write bit, recorded/fsynced intent, and
   restored every original mode. No file modes, ACLs, flags or ownership changed.
3. At 23:54:51-23:55:02 explicit resume completed under the original approval.
   Independent checks confirm no approved path remains, all 25 modes are restored,
   and all 65 retained guard files have unchanged hashes.

No wildcard or recursive directory deletion, no ambiguous missing-file inference,
and no automatic retry were used. Each deletion has a durable intent/completion
record; the resume receipt binds the first receipt and journal hashes. Only this
first partial execution is resumable by this operator path; nested or unexplained
history fails closed. Privileged OS/root actors are outside the local-user guard.

## Protected Product Data

Original Workbench, lean Workbench and research pilot database hashes match their
pre-execution values. The local App still has 123 records; native execution and
automatic scheduling remain disabled. No frontend, model, schema, monitoring,
canonical research or main-branch change accompanied this cleanup.

Unique/private historical databases, backups, excluded profiles/links and dirty
worktrees were not deletion targets. They still need their own recovery and
approval evidence. The approximately 471.5 MiB active bundle is separate from the
remaining 20.62 GiB historical/development footprint.

## Verification And Receipts

Focused safety checks: **43 passed**, including authentic approval/window binding,
full preflight, forged resume rejection, frozen-mode restoration and expiry,
interrupt journaling, open descriptors, telemetry failure and strict legacy policy.
Final frozen-code post-cleanup regression: **2,982 passed / 44 optional skips**
(completed after midnight on 2026-10-16, Asia/Shanghai), with the same three known
warnings. See [current progress](../context/current-progress.md). Earlier failed attempts remain
local diagnostics. No private receipt/raw research is published in Git.

Private packet: `artifacts/runs/2026-10-15/disposable-cleanup-v01/`:
`approval.private.json`, `execution/`, `resumed-execution/`, source/protection checks
and test XML/logs. Source checkpoint: `9fb5d65e09c71a459e04aee44b5ceb87792de520`.
There is no authority to reuse or extend this approval for future cleanup.
