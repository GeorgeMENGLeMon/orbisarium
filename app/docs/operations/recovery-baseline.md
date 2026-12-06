# Recovery Baseline

The recovery baseline inventories the existing GetInformation repository and runtime before
cleanup, migration, or Git initialization. It authorizes no deletion.

## Create the Inventory

```bash
python3 scripts/build_recovery_manifest.py \
  --repo-root . \
  --runtime-root . \
  --dry-run
```

The command writes a timestamped directory under `artifacts/recovery/` containing:

- `manifest.json`: machine-readable file metadata and retention classes;
- `manifest.md`: counts, byte totals, and the largest non-secret files.
- `manifest.json.sha256`: digest used to bind later retention plans and approval receipts.

The command does not follow symlinks. Files under `.secrets/`, `secrets/`, or
`browser-profiles/`, plus non-example `.env` files, are classified as `secret_excluded`.
Their contents are never read or hashed, and their paths are anonymized in output artifacts.

## Retention Classes

| Class | Meaning |
| --- | --- |
| `secret_excluded` | Credentials, browser profiles, cookies, and private runtime secrets. Never commit or delete through ordinary retention. |
| `immutable_evidence` | Source evidence, private snapshots, and source documents requiring preservation. |
| `active_research` | Current research reports and published research views. |
| `reproducible_run` | Run artifacts that may be compacted only after capsule and provenance checks. |
| `runtime_state` | Databases and dumps requiring database-aware backup or migration. |
| `retained_backup` | Existing backup material pending restore verification and retention review. |
| `artifact_unreviewed` | Generated artifacts requiring a manifest decision before deletion. |
| `ephemeral` | Rebuildable caches and dependency outputs. |
| `source_or_configuration` | Source code, tests, contracts, configuration, and documentation. |

## Safety Contract

1. Review `manifest.md` and the later retention proposal before deleting anything.
2. Never move browser profiles or authentication material into Git or ordinary backups.
3. Preserve content hashes for evidence and recoverable runtime state.
4. Database files are handled by database-aware backup/restore steps, not file deletion alone.
5. A cleanup command requires an approval receipt that references the exact manifest hash.

## Git Baseline

The repository baseline includes source code, tests, contracts, configuration, skills,
documentation, systemd units, and launchd definitions. It excludes artifacts, databases,
backups, logs, dependencies, worktrees, and all secret material through `.gitignore`.
