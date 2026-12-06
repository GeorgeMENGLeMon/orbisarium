# Storage Budget and Disk Policy

GetInformation production VPS deployments are OS-disk-only by default. The
runtime remains at `/opt/getinformation`, but that path must resolve to the same
filesystem as `/`.

## Production limits

The committed non-secret policy is `config/storage-policy.env`:

| Boundary | Limit |
| --- | ---: |
| Block disks visible to the host | 1 |
| Runtime filesystem usage | below 75% |
| Runtime filesystem free space | at least 15 GiB |
| `artifacts/` logical bytes | 12 GiB |
| `backups/` logical bytes | 3 GiB |
| `data/` logical bytes | 8 GiB |
| `logs/` logical bytes | 2 GiB |

`daily-heavy`, `exploration`, `experiments`, and `research-institute` contracts
run the storage guard during preflight. Production systemd units load the same
policy, and the hourly health monitor reports violations.

## Provisioning rule

- Do not create or attach a managed data disk for GetInformation by default.
- Do not resize the OS disk above 64 GiB as an automatic repair.
- Archive cold artifacts and recovery bundles to the private Azure Storage
  account before considering disk growth.
- Any disk creation, attachment, resize, or storage-policy exception requires a
  human-approved change with a cost estimate, retention analysis, and rollback
  plan.
- An Azure Policy assignment at the production resource-group scope denies VM
  data-disk attachment. Temporarily changing that policy is itself an explicit
  approval action.

The checked-in policy rule is
`infra/azure/policies/deny-vm-data-disks.json`. The production assignment name
is `getinfo-deny-vm-data-disks-prod` and its scope is limited to
`RG-GETINFORMATION-STUDENT-PROD`.

## Pressure response

When a budget is crossed, heavy runs stop at preflight. The system may propose a
manifest-driven retention plan, but it must not delete immutable evidence,
secrets, or unapproved data. The preferred response order is:

1. stop new heavy writes;
2. remove reproducible temporary output through the approved retention flow;
3. upload verified cold bundles to private object storage;
4. restore the free-space floor;
5. resume contracts only after the storage guard passes.
