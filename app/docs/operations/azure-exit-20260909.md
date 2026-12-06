# Azure Exit and Source Recovery

## Source of This Snapshot

- Main source: `goal/shunyu-agent-systems-golden`, including its working-tree edits.
- Original destination repository history is retained; no force push is required.
- Separate reader/dossier work is preserved on an archive branch.
- Original local repositories and their Git history remain intact.

This is a source migration, not a deployment or a completed production-acceptance
run. Existing contracts and model settings are preserved as found. Do not assume
that endpoint credentials, model availability, or historical acceptance results
are still valid.

## Private Recovery Data

The local backup directory is
`/Users/mengqingliu/Project/GetInformation/_private-backups/azure-exit-20260909`.
It is accessible only to its owner and must not be committed or uploaded to GitHub.

It holds PostgreSQL logical dumps, project files and source captures, SQLite
runtime data, report artifacts, deployment versions, cloud-blob backups, a local
Git-history bundle, and private authentication/configuration material.

Database restores are tested in an isolated local PostgreSQL instance, with
per-table counts compared against the source. SQLite integrity and archive
checksums are verified separately. The final local exit receipt records cloud
deletion and backup verification outcomes.

Reinstallable virtual environments, package caches, editor server binaries, and
redundant server-side historical backup copies are excluded from the fresh file
archive. Current data and artifacts are preserved. The old Azure blob backups are
downloaded separately before removing the storage account.

## Before Running Again

1. Select a local or new-server runtime deliberately. Keep schedules disabled.
2. Recreate dependencies using the project manifests; do not execute old cloud
   deployment scripts merely to inspect a report.
3. Restore data outside the Git checkout and verify the restored database.
4. Install credentials from the private backup with owner-only permissions; check
   their validity without printing them or adding them to Git.
5. Test the narrow Target Radar workflow before considering scheduled operation.
6. Review the budget and explicitly approve any new cloud resources.
