# StudyOS Draft Queue Integration

GetInformation exports private reading products into a draft queue instead of writing directly into final StudyOS knowledge folders.

## Default behavior

- On the Mac, if `/Users/mengqingliu/StudyOS` exists, exports go to `/Users/mengqingliu/StudyOS/_Inbox/GetInformation`.
- On VPS or any machine without the StudyOS vault, exports go to the current run artifact directory under `studyos-drafts`.
- The exporter writes a `studyos_exports` row so WebUI and future curator jobs can inspect export status.

## Environment overrides

```bash
GETINFO_STUDYOS_VAULT=/Users/mengqingliu/StudyOS
GETINFO_STUDYOS_DRAFT_ROOT=/Users/mengqingliu/StudyOS/_Inbox/GetInformation
```

`GETINFO_STUDYOS_DRAFT_ROOT` wins when both are set.

## Contract step

`contracts/daily-heavy-intelligence.yaml` now runs `studyos.export` after `report.generate` for:

- `ai_daily_brief_obsidian_private`
- `research_brief`
- `ai_daily_brief_en`

After quality-passed topics have been synchronized into immutable dossier
snapshots, the same contract runs:

```text
studyos.export_dossiers
zotero.export_dossier_papers
```

`contracts/research-institute-cycle.yaml` uses the same two steps. This makes
the dossier snapshot, rather than an ad-hoc report summary, the handoff boundary.

## Dossier notes

`studyos.export_dossiers` writes:

```text
<run artifacts>/dossiers/<slug>-<snapshot-hash>.md
<run artifacts>/dossiers/<slug>-<snapshot-hash>.html
<draft root>/Dossiers/<slug>.md
```

The draft note frontmatter records:

```text
source_run_id
dossier_id
snapshot_id
snapshot_sha256
topic_id
privacy_scope
evidence_ids
```

The exporter refuses a dossier whose canonical snapshot JSON no longer matches
its stored SHA-256. Re-running the same snapshot is idempotent: the versioned
artifact remains addressable while the StudyOS draft path points at the latest
accepted snapshot.

## Zotero handoff

Zotero integration is a portable import queue, not a direct mutation of
Zotero's internal database. It emits:

```text
BibTeX
RIS
JSON manifest
```

Set `GETINFO_ZOTERO_IMPORT_ROOT` to override its location. A local PDF is
referenced only when the canonical file already exists; the exporter does not
fabricate a download. Human or Zotero import remains the promotion step.

## Privacy boundary

The exporter only copies rendered Markdown reports and prepends frontmatter with run/report/evidence metadata. It does not copy browser profiles, secrets, API keys, or private login state.

Dossier exports preserve their declared privacy scope. Public/social renderers
must not consume private dossier evidence merely because the private StudyOS
draft exists.
