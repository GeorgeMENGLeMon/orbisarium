# Legacy Research State to Dossier Migration

This migration projects the legacy research tables into durable Research Dossiers. It does
not delete, update, or compact the legacy database.

## Safety model

- The source SQLite database is opened with `mode=ro` and `PRAGMA query_only=ON`.
- Dry-run is the default. `--apply` is required before the target is written.
- Source and SQLite target paths must differ.
- A dry-run against a SQLite target uses a temporary copy. The requested target path is not
  created or modified.
- A PostgreSQL URL is read from an environment variable and is never printed or stored in the
  receipt.
- Existing smoke, fixture, dry-run, simulation, and explicitly synthetic result records are
  quarantined. They are not promoted as research evidence.
- Every imported object has deterministic identity. Re-running the migration deduplicates
  records and does not append duplicate migration events.

## Mapping

| Legacy state | Dossier representation |
| --- | --- |
| `research_topics` | one candidate `research_dossier` per topic |
| `topic_evidence` | `dossier_evidence` with original layer, privacy, URL, and strength |
| linked `source_documents` | original-document evidence links |
| `analysis_artifacts` | analysis evidence links; legacy pass does not validate the dossier |
| `research_hypotheses` | typed `dossier_hypotheses` |
| `forecast_items` | typed `dossier_forecasts` |
| `experiment_blueprints` | typed dossier actions plus provenance links |
| `experiment_runs` | experiment-result links, except quarantined synthetic runs |
| `research_action_items` | typed dossier actions |
| `report_outputs` / `studyos_exports` | output links; they are not treated as evidence of truth |

All imported dossiers remain `candidate`. Legacy `pass` labels, rendered reports, and
`executed_passed` experiment labels do not qualify as a new-system research receipt.

## Local dry-run

```bash
cd /Users/mengqingliu/Project/GetInformation/getinformation-codex
python3 scripts/migrate_legacy_research_state.py \
  --source data/runtime.sqlite \
  --target artifacts/migration/dossier-preview.sqlite \
  --dry-run \
  --report artifacts/migration/dossier-dry-run.json
```

Review these receipt fields before applying:

- `source_counts`: source rows considered by table.
- `planned_dossiers`: topics that would create dossiers.
- `quarantined`: records excluded as obvious non-production evidence.
- `skipped`: records that could not be linked to a topic.
- `failed`: row-level migration failures; this must be zero before production use.
- `source_sha256`: logical hash of the source rows read in the migration snapshot.
- `target_sha256`: logical hash of all dossier tables after the operation.
- `records`: per-row imported, deduplicated, quarantined, skipped, or failed receipts.

## Apply to a disposable SQLite preview

Create or verify a recovery backup first, then run:

```bash
python3 scripts/migrate_legacy_research_state.py \
  --source data/runtime.sqlite \
  --target artifacts/migration/dossier-preview.sqlite \
  --apply \
  --report artifacts/migration/dossier-preview-apply.json
```

Run the same command again and verify:

- `migrated_dossiers` is zero;
- `existing_dossiers` equals the topic count;
- `failed` and unexpected `skipped` are zero;
- target counts remain stable;
- no duplicate `dossier.legacy_state_imported` event appears.

## Apply to PostgreSQL

Only run this after PostgreSQL schema migrations, a successful SQLite preview, and a verified
database backup/restore receipt.

```bash
export GETINFO_DATABASE_URL='postgresql://...'
python3 scripts/migrate_legacy_research_state.py \
  --source data/runtime.sqlite \
  --target-database-url-env GETINFO_DATABASE_URL \
  --apply \
  --report artifacts/migration/dossier-postgres-apply.json
```

The script does not echo `GETINFO_DATABASE_URL`. Keep the environment file outside the repo
with owner-only permissions.

## Failure handling

The migration is resumable. Successfully imported rows remain deterministic and are
deduplicated on the next run. A row-level error is written as `failed` and does not silently
become `skipped`. Do not transition migrated dossiers beyond `candidate` until the new
grounding, investigation, critic, and research-receipt gates have run.
