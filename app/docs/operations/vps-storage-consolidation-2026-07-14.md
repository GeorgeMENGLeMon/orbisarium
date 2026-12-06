# VPS Storage Consolidation - 2026-07-14

## Result

- VM: `vm-getinfo-student-01`
- Resource group: `RG-GETINFORMATION-STUDENT-PROD`
- Runtime path: `/opt/getinformation`
- Runtime filesystem: OS disk `/dev/sda1`
- Remaining managed disks: the 64 GiB OS disk only
- Deleted managed data disk: `disk-getinfo-data-01` (128 GiB E10)
- Deleted temporary snapshot: `snap-getinfo-data-pre-detach-20260714`
- Post-migration root usage: approximately 20 GiB used, 42 GiB free

The runtime path did not change, so systemd units, PostgreSQL connection
configuration, Sub2API, CLIProxyAPI, and WebUI paths did not require migration
aliases.

## Recovery proof

The source and OS-disk staging trees were synchronized with `rsync` and then
compared using checksum mode. Both contained 73,966 regular files, with no
content differences reported.

The private Azure Storage account contains the independently verified recovery
set under:

```text
backups/pre-data-disk-removal-20260714/
```

It includes:

- `getinformation-runtime-20260712T200741Z.tar.gz`
- its SHA-256 and verification JSON
- `postgres-20260712T191853Z.dump`
- database checksums

Two independent `rclone check` runs reported zero differences across all five
objects.

## Acceptance checks

- SSH remained available after Azure detach.
- `/opt/getinformation` resolves to the root filesystem.
- PostgreSQL, Sub2API, CLIProxyAPI, and WebUI services are active.
- WebUI `/healthz` returns pass.
- `runtime.sqlite` passes `PRAGMA quick_check`.
- 58 report files and more than 64,000 artifact files remained discoverable.
- The production storage guard passes all topology, capacity, free-space, and
  path-budget checks.

## Known pre-existing issue

One historical run capsule is corrupt and retains a rollback journal:

```text
artifacts/runs/2026-06-28/
exploration_backlog_20260628T092533Z_320728a1/run.sqlite
```

The corruption existed before migration and the source/destination files were
checksum-identical. It remains preserved for forensic recovery and must not be
used as evidence that the storage move lost data.

## Cost and topology controls

- Azure Policy assignment `getinfo-deny-vm-data-disks-prod` denies VM data-disk
  attachment in the production resource group.
- `config/storage-policy.env` sets one-disk topology and runtime budgets.
- Heavy contracts require `storage_guard` at preflight.
- The hourly health monitor reports the same storage checks.
- Cold recovery material goes to private object storage instead of a dedicated
  managed disk.
