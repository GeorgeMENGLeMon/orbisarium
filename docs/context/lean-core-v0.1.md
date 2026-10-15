# Lean Core Consolidation V0.1

Follow-up: the user approved the exact disposable test batch. [Execution result](../operations/disposable-test-execution-v0.1.md)
confirms 13,051 files / 2.24 GiB allocated removed; the original zero-reclaim
measurements below describe the first pre-approval delivery, not current status.

Reviewed 2026-10-15. Based on PR #3 / `aa6b9d1`, not old main.
Current engineering branch: `codex/lean-core-consolidation-v01`.

## User-visible Outcome

A clean installed Workbench serves built UI, real Library/Reader records, exact
source versions and persistent annotations outside the repository. It retains
saved investigations/questions/proposals and exports the same service-generated
Markdown handoff as the existing App. **No new native session is authorized or
started in this round.** Start/Continue are not claimed as fresh live acceptance.

The isolated clone initially contained 122 timeline records and 243 hash-verified
document objects. A genuine new capture of Lilian Weng's 2023 Agent article added
one readable 47,753-character document: 123 records, not 123 today's news. Its
publication date remains 2023-06-23; capture time is 2026-10-15. A real annotation
was persisted on that version. Reader/evidence URLs and stored body hashes agree.

Saved draft handoff, read-only research APIs and a 503 rejection of Start were
checked. An unbound historical native lineage rejected continuation; no fallback,
history import, approval or canonical mutation was attempted. Three evidence-bound
research-question proposals and four saved analyses survived the clone; there are
no approved formal questions/threads in this pilot. This demonstrates
safe explicit handoff, not migration compatibility of a native thread.

## Reproduce

Build `webui` normally, then run [the installer](../../scripts/install_lean_core.py)
with a fresh `--destination`, an explicit optional `--clone-from` verified local
workspace and optional `--with-worker`. It creates new environments from packages,
copies built static assets and uses the existing verified workspace clone service.
It does not copy old outputs, credentials, complete source trees or native history.
Failed installations are retained rather than overwritten. Local clones are not
independent backups or deletion authority.

```bash
/path/to/bundle/backend/bin/python -m getinfo.core serve \
  --root /path/to/bundle/state --assets /path/to/bundle/ui --port 5181
/path/to/bundle/backend/bin/python -m getinfo.core handoff \
  --root /path/to/bundle/state --run-id SAVED_PRODUCT_RUN_ID
/path/to/bundle/backend/bin/python -m getinfo.core measure --root /path/to/bundle
```

The served package binds loopback, retains session/Origin protection and exposes
saved discovery reads without constructing a native executor. Manual public HTML
imports still work. Broad source refresh is user-triggered, not scheduled. No node
modules or source checkout is needed to serve the built app.

Installer receipts include wheel SHA, baseline commit, dirty-tree flag and exact
installed versions. The first acceptance wheel came from the tested working tree,
so it is explicitly marked dirty, not falsely attributed to the old commit alone.
SQL schema and all 28 migrations are packaged; no schema/migration changes were
made. Neither `PIL` nor `pypdf` is installed in the clean backend.

## Allocated Footprint

Measured from file allocation (`st_blocks * 512`) and cross-checked with `du`.
Directory entries/hardlinks are counted once; symlinks are not followed.
These are not APFS exclusive-block estimates.

| Part | First Clean Install Allocated Bytes |
| --- | ---: |
| Backend, including installed source and SQL | 54,145,024 |
| Isolated SDK worker, including pinned native binary | 374,796,288 |
| Built UI including fonts | 909,312 |
| SQLite plus verified document objects | 63,266,816 |
| Entire initial bundle, receipts included | **493,125,632 (~470.3 MiB)** |

The runtime is below the approximately 1 GiB target without deleting history or
sharing old venvs. It is not a self-contained OS/Python distribution: base Python,
system libraries and any pre-existing account auth/native history are external
shared dependencies. No new native history exists for this run, and no login
material was read or copied into the bundle. Historical pilot transport artifacts
(about 4.2 MiB) remain at their original location, not cloned as runtime needs.

Before consolidation the developer environments measured 71,420 KiB backend +
398,308 KiB worker + 196,236 KiB frontend dependencies, plus source/state/builds.
They remain preserved; they are **not** the clean product runtime or reclaimed
space. Development `node_modules` alone is 196,236 KiB, unnecessary for serving.
Fresh captures, bytecode, annotation writes and validation receipts grow the
bundle slightly; final measurements are in the acceptance/progress receipt.

After capture, restart and validation: **482,784 KiB (471.5 MiB)** for the whole
bundle. The project parent is **23,941,976 KiB**, up 21,564 KiB from the baseline,
not down; new source/review artifacts account for additional workspace storage.
The separate clean bundle is additional disk use until old artifacts are approved
for deletion. This is consolidation of the active set, not physical reclamation.

The project parent initially occupied **23,920,412 KiB (~22.81 GiB)** including
nested old checkouts, artifacts and backups. The new runtime is outside that
parent and uses additional storage. No old installation, test database or backup
has been deleted. Total historical footprint is not reduced merely by measuring
a smaller active set. **Actual old-data reclaimed bytes: 0.**

## Retired From The Default Path

- Workbench registers sources/profiles plus existing Workbench/research routes,
  not experiment, operations, research-run or agent-control-plane APIs.
- Legacy routers load only through the explicit legacy app profile; existing
  entrypoints/tests retain compatibility. Old Azure/VPS/contracts/HotpotQA code
  remains for now because explicit tools still depend on it. No blanket deletion
  or duplicated in-repo archive was made.
- PDF extraction and image processing are optional extras/lazy imports. Existing
  behavior remains tested with the full development extras installed.
- README no longer describes systemd/VPS or the full experiment chain as the
  default product. Frozen contracts, Figma and Automation Registry are unchanged.

## Knowledge And Approval Gates

Canonical [product decisions and engineering playbooks](legacy-recovery/architecture-decisions.md)
now explain why the experiment chain was retired, how sessions differ from
product runs, SQLite contention, packaging and the limits of historical results.
[Historical research summaries](legacy-recovery/research-sample-v0.2.md) retain
their own provenance instead of duplicating all raw research into Git.

Private readable continuation: `artifacts/recovery/lean-core-v01/research-continuity.private.zh.md`.
It relates A-SR feedback routing, AV-AIVAT's guarantee boundaries and the mislabeled
canary to concrete open questions, without auto-promoting them. The previous five-item
digest remains the detailed reading source. No complete recovery of inaccessible
chat histories is claimed. Deep learning notes stay in StudyOS.

[Disposable test policy and exact batch](../operations/disposable-test-retention-v0.1.md)
covered 13,051 files / 2,400,550,912 allocated bytes, subsequently approved and
executed with the separate operator path. The review script remains read-only.
Unique DBs/private evidence/backups and
dirty worktrees remain blocked on independent recovery/preservation evidence.

## Verification Boundaries

- Clean wheel, unrelated-directory startup, SQL resources and optional-dependency
  absence were checked in the actual installed environment.
- Real capture/annotation/source/handoff validation lives locally under the clean
  bundle's `acceptance/`; tests use separate fixture state, never the original DB.
- New negative tests cover import/API separation, handoff without new runs,
  read-only execution denial, allocation, stale cleanup manifests and link escapes.
- Final suite counts, screenshot review and the verified pushed implementation
  SHA are recorded in [current progress](current-progress.md), not guessed here.
- Runtime checkpoint full regression: 2,952 passed / 44 optional skips. After the
  review-only proof validator tightened, final targeted regression: 48 passed /
  2 optional skips (including 14 disposal-validator cases); worker checks: 29
  passed. Frontend: 41 passed, types/build pass; browser: 24 passed across four
  widths. Live 1440/390 screenshots have no page overflow; original UI is unchanged.
  The only live console error was the existing absent favicon (404).
- Actual server restart retained the new annotation. Pilot and clean-copy
  canonical assertion/question/revision/thread/signal hashes agree; three pending
  question proposals remain unapproved. No formal question is falsely claimed.
- Original Workbench DB remains SHA-256
  `c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`.
  No timers, cloud, GPU work, new native sessions, main merge or old-data deletion.
