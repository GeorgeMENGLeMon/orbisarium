# Runtime Retention and Emergency Recovery

This runbook governs storage cleanup for GetInformation. Retention is a recovery operation, not a
general-purpose delete command.

## Safety Contract

No runtime file may be deleted unless all of these artifacts agree:

1. A complete recovery manifest with no traversal or hashing gaps.
2. A retention plan bound to the manifest SHA-256.
3. A version 2 runtime bundle with a complete `checksums.json`.
4. A full extraction on an off-host or expanded-volume target.
5. A passing SQLite integrity check, verified public source-object hashes, and,
   for production, a real PostgreSQL restore into a disposable database.
6. A user-reviewed approval receipt naming exact action IDs and expiring within two hours.
7. A second explicit `--execute` flag.

The planner never authorizes deletion on its own. Private captures, source documents, reports,
runtime state, secrets, and browser profiles are protected. Secrets and browser-profile contents are
never read or hashed by the recovery inventory.

A database row or rendered report is not proof that the underlying source is
recoverable. Public source-document objects may be removed only when a version
2 bundle contains the referenced object and restore acceptance has verified its
database-recorded SHA-256. Private objects require a separately approved private
recovery path; their absence from the public bundle is intentional and never
authorizes deletion.

## 1. Build a Read-Only Plan

Local runtime:

```bash
python3 scripts/retention_plan.py \
  --runtime-root /path/to/getinformation-runtime \
  --output artifacts/recovery/local-retention-plan.json
```

VPS runtime, streamed to the local machine without writing another large artifact on the VPS:

```bash
python3 scripts/retention_plan.py \
  --remote info \
  --runtime-root /opt/getinformation \
  --output artifacts/recovery/vps-retention-plan.json
```

The remote scan can take a long time because deletion candidates require complete SHA-256 hashes.
It is read-only. Review `delete_after_approval`, `archive`, and `quarantine` separately.

## 2. Prove Recovery

New runtime bundles are streamed directly into tar/gzip and include hashes for every regular member.
The exporter does not duplicate the entire runtime tree in a temporary directory. Legacy bundles
without `checksums.json` can still be inspected manually, but cannot satisfy this cleanup gate.

Run the verifier on a machine or mounted volume with enough capacity:

```bash
python3 scripts/verify_recovery_bundle.py \
  --bundle /safe/location/getinformation-runtime-YYYYMMDD.tar.gz \
  --plan artifacts/recovery/vps-retention-plan.json \
  --restore-target /safe/restore-proof \
  --output artifacts/recovery/vps-recovery-proof.json
```

Production verification requires `GETINFO_RECOVERY_TEST_DATABASE_URL` to name a disposable, empty
PostgreSQL database. `--no-require-postgres` is only valid for non-production tests that have no
PostgreSQL state.

## 3. User Checkpoint

After reviewing exact action IDs and the plan SHA-256:

```bash
python3 scripts/create_retention_approval.py \
  --plan artifacts/recovery/vps-retention-plan.json \
  --recovery-proof artifacts/recovery/vps-recovery-proof.json \
  --action-id ACTION_ID_1 \
  --action-id ACTION_ID_2 \
  --confirmed-plan-sha PLAN_SHA256 \
  --approved-by OPERATOR \
  --output artifacts/recovery/cleanup-approval.json
```

There is intentionally no `--all` switch. Any plan, proof, hash, action, or expiry mismatch fails
closed.

## 4. Validate, Stop Writers, Execute

Validate only:

```bash
python3 scripts/retention_execute.py \
  --plan artifacts/recovery/vps-retention-plan.json \
  --approval-receipt artifacts/recovery/cleanup-approval.json
```

Immediately before execution, stop all GetInformation writers and verify no backup, collector,
contract, WebUI mutation, or database writer remains active. Then execute the reviewed set:

```bash
python3 scripts/retention_execute.py \
  --plan artifacts/recovery/vps-retention-plan.json \
  --approval-receipt artifacts/recovery/cleanup-approval.json \
  --remote info \
  --execute \
  --receipt-output artifacts/recovery/cleanup-execution.json
```

The remote executor validates every approved file's path, regular-file type, size, inode, and
SHA-256 before unlinking the first file. It cannot execute `keep_online`, `archive`, or unapproved
actions.

## Runtime Health

The VPS health service checks all of the following:

- runtime-volume usage below `GETINFO_DISK_CRITICAL_PERCENT` (default 85)
- PostgreSQL accepts connections when required
- no failed `getinfo-*` systemd units
- WebUI `/` and `/healthz` both return non-empty HTTP 200 responses
- a runtime bundle exists within `GETINFO_BACKUP_MAX_AGE_HOURS` (default 36)

The backup service requires the `/opt/getinformation` mount, runs at idle I/O priority, performs a
capacity preflight, streams bundle content, and writes its output atomically.

## Current VPS Gate

As of the first July 2026 audit, the Azure VPS runtime volume was full, PostgreSQL was down, and the
available bundles were legacy bundles without member checksums or a proven restore target. Cleanup
must remain blocked until storage is expanded or an off-host target is attached, a new version 2
bundle is produced, and the full restore proof passes.
