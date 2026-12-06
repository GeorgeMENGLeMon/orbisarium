# Recovery Validation and Integration Status

## Main Branch

`main` contains the newer Target Radar source snapshot, originally published as
`63948ce`. The recovery fixes are applied directly on top of that snapshot. This
is not a completed research run or a claim that live source access works today.

The Azure deployment is removed. Cloud deployment templates remain historical
configuration, not permission to recreate resources. Keep all schedules paused.
No credentials, database dumps, or collected artifacts are added to Git.

## Verified Repairs

- Golden finalization no longer passes state-attestation metadata as scoring
  arguments. Existing binding, governed-execution, replay, and quality checks
  remain in place.
- Migration tests account for all 28 existing migrations while retaining the
  checksums of immutable historical migrations.
- Paper Atlas upgrade tests use hash-pinned historical source fixtures instead
  of assuming that old, private Git commits exist in every clone.
- Eight production-data HotpotQA checks accept an explicit external authority
  directory. No data configured means an explicit skip; an incomplete configured
  export is a failure. Production identity and tamper assertions are unchanged.

## Verification on 2026-09-09

- Before repairs: 20 failed, 2,558 passed, 31 skipped.
- After repairs, source-only suite: 2,570 passed, 39 skipped.
- Golden runtime plus Expert Lens runner: 67 passed.
- HotpotQA benchmark/request tests with the retained original data: 23 passed.
- Source compilation succeeded; the working-tree secret scan found no leaks.

Of the 39 source-only skips, 14 require PostgreSQL, 17 are existing checks for a
real frozen HotpotQA workload, and 8 require the newly explicit authority path.
The 23-test run above includes those last 8 checks; it does not cover the other
31 skipped checks. An AnyIO deprecation warning remains in the test dependency
stack. No live model calls or new experiments were performed.

## Archive Branch Boundary

`archive/azure-production-20260909` contains no additional business-code changes
relative to the recovered main snapshot. Its differing files are migration
metadata, generated package metadata, tests, and a script executable bit. Do not
replace newer main source with this production snapshot.

`archive/dossier-first-rebuild-20260909` remains a separate reader/research
snapshot. A comparison using the original common source commit `c737c05` found
37 content-conflict files, including collectors, runtime projection, research
contracts, and tests. This archive has not been merged wholesale. A merge that
simply chooses one side would lose newer Target Radar or older reader features.
Preserve it until each feature group has been reconciled and tested.

## Next Work

1. Restore a read-only local library and report entry point from the verified
   backup, outside Git. Distinguish archived publication dates from new activity.
2. Check the current Target Radar source registry and explain each target's
   coverage, failed captures, missing sources, and last successful update.
3. Reconfigure a deliberately selected local model endpoint. The removed VPS
   endpoint is not a working provider. Keep missing review explicitly degraded.
4. Reconcile reader presentation and opportunity tracking in small changes,
   preserving current source binding, model policy, and quality gates.
5. Run the narrow `contracts/target-radar-daily.yaml` once before proposing any
   automation. It excludes the large daily-heavy and experiment workflows.
