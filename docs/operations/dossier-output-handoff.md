# Dossier Output Handoff

This document defines the stable delivery boundary between the research runtime
and human reading tools.

## Canonical state

The canonical research result is the immutable dossier snapshot and its linked
evidence, Paper Atlas, governed foresight operations, experiments, evaluations,
and decisions. Markdown, HTML, StudyOS notes, and Zotero files are projections;
none of them may silently become the source of truth.

```text
runtime state
-> immutable dossier snapshot
-> Markdown and HTML projections
-> StudyOS draft note
-> Zotero import queue
-> WebUI workspace
```

Every projection must retain enough identity to return to the snapshot:

```text
dossier_id
snapshot_id
snapshot_sha256
topic_id
evidence_ids
run_id
privacy_scope
```

## Reading surfaces

### WebUI

The dossier workspace is the live inspection surface. It shows evidence,
questions, hypotheses, graph relations, Paper Atlas, experiments, and review
history from one API projection. Optional schema gaps degrade only the affected
section; they do not hide otherwise readable core dossier state.

Large sections are paginated in the browser. The API retains the complete
ledger, while the page initially renders 20 items and expands on demand.

### Markdown and HTML

`studyos.export_dossiers` produces a version-addressed Markdown and HTML pair in
the run artifact directory. These are suitable for inspection, attachment, and
portable archival. They are generated from a verified snapshot and linked
experiment state, not from a collector summary.

### StudyOS

The latest snapshot is written only to:

```text
_Inbox/GetInformation/Dossiers/
```

It remains a draft until reviewed. Set either:

```bash
GETINFO_STUDYOS_VAULT=/path/to/StudyOS
GETINFO_STUDYOS_DRAFT_ROOT=/path/to/custom/draft-root
```

The explicit draft-root variable wins.

### Zotero

`zotero.export_dossier_papers` writes a BibTeX file, RIS file, and JSON manifest
to the configured queue:

```bash
GETINFO_ZOTERO_IMPORT_ROOT=/path/to/zotero/import-queue
```

This preserves portability and avoids writing into Zotero's private database.
Import is an explicit human/Zotero action.

## Privacy

- Public VPS bundles include verified public source objects.
- Private browser state, cookies, and private originals never enter the public
  bundle.
- Private dossiers may render to the private StudyOS queue and private WebUI.
- Public/social projections require separately validated public evidence.
- A private source may guide personal priority but does not become a public fact
  without public corroboration.

## Acceptance

A handoff is complete only when:

1. the dossier snapshot hash verifies;
2. linked source and experiment identities resolve;
3. Markdown and HTML artifacts are registered in `report_outputs`;
4. the StudyOS export records its target and privacy scope;
5. the Zotero manifest contains traceable dossier/evidence/snapshot IDs;
6. the WebUI can read the dossier even when an optional subsystem is absent;
7. a portable restore verifies SQLite and public source-object hashes.
