# Current UI Data Grounding Report

Audit date: **2026-10-04, Asia/Shanghai**. Repository inspected: `24e95c1`.
Scope: local Workbench data and implementation, repository directory records, and a bounded read of the current Figma Make file. **No UI, Approved Figma design, runtime configuration, database, collector or timer was changed.**

Follow-up, 2026-10-05: [Architecture Freeze / Contract Pass](model-v0.1/README.md)
adds the proposed two-axis model, temporal/relation/question/search semantics and
separately labeled grounded/fictional contract examples. This original snapshot
and its counts/date remain unchanged. The new contract is pending model approval,
not an implemented migration or replacement for this audit.

## Read first

The system has usable local reading records and a substantial curated directory, but it does **not** yet have rich, source-backed career profiles or a populated factual relationship graph in this runtime. A filled-out Make profile is not evidence that these backend records exist.

| Local observation | Actual result |
|---|---:|
| Canonical entities / imported directory records | 140 / 140 |
| People / labs / teams / university groups among those entities | 52 / 33 / 15 / 24 |
| Other kinds, including organizations, seminar and community | 16 |
| Directory-derived concepts / recommended reading links | 111 / 113 |
| Workbench reading entries / logical documents | 110 / 110 |
| Original versions / clean representations | 111 / 111 |
| Current entries with original + clean checksum checks passing | 110 / 110 |
| Stored passage anchors | 7,174 |
| Factual entity edges / profile claims / evidence spans / annotations | **0 / 0 / 0 / 0** |
| Local jobs / source-health records | 2 / 3 |

The empty legacy `people`, `labs`, `publications` and `research_topics` tables do **not** mean the directory is empty. The current Library reads canonical `entities` plus `wb_directory_records` and computes concepts/reading recommendations. Conversely, 7,174 passage anchors do not mean 7,174 verified claims.

The largest immediate data gaps are **89/110 missing publication timestamps**, **100/110 missing event-to-entity bindings**, and **139/140 targets with no linked local activity**. No local entry has an attached version-bound analysis. This audit does not extrapolate these local counts to older VPS backups or all previous conversations.

## Deliverables

- [Backend → UI field map](backend-ui-field-map.md): all 12 requested concepts, tables, runtime endpoints and frontend counterparts.
- [Current Make field audit](make-field-audit.md): observed fields, real equivalents, demo-only values, missing data and exact inspection limits.
- [Density and edge cases](density-and-edge-cases.md): measured lengths, graph sizes, dates, sparse sections and identity collisions.
- [Missing-data report](missing-data-report.md): what can be bound now and what must remain absent.
- [Recommended contract](contract.md) and [TypeScript DTO](contract.ts): offline data boundary, provenance and safe rendering rules.
- [fixtures.json](fixtures.json): normalized, source-traceable snapshot, suitable for adapter work without production API calls.
- [density-audit.json](density-audit.json): full population measurements, not just measurements of the selected fixtures.
- [build_fixtures.py](build_fixtures.py) and [validate_fixtures.py](validate_fixtures.py): reproducible read-only export and offline checks.
- [test_validation.py](test_validation.py): negative checks to ensure the validator rejects invented or mismatched fixture values.

## Fixture coverage

| Scenario | Selected real record | Boundary |
|---|---|---|
| Rich person | Tri Dao | Rich **directory**: 4 channels, 2 directions, 3 recommended links. No invented career history. |
| Medium person | Percy Liang | Identity page, rationale and one direction; no representative-work or career claims. |
| Sparse person | Lilian Weng | Name and X entry; no biography, portrait or topic filler. |
| Identity-resolution caution | Hao Zhang (UC San Diego) | The catalogue explicitly warns about same-name researchers. No second grounded same-name person was found. |
| Make comparison | Shunyu Yao | Real record is sparse; do not inherit the demo's activity dates or source-channel labels. |
| Small graph | Tri Dao neighbourhood | 6 nodes / 5 catalogue-association edges, one hop. |
| Medium graph | AI infra neighbourhood | 15 nodes / 14 association edges, up to two hops, bounded sample. |
| Denser graph | AI infra neighbourhood | 22 nodes / 23 association edges, up to three hops. Not a dense factual collaboration network. |
| Short Reader | Stored Stanford SAIL announcement | 249 characters; publication date unknown. |
| Long Reader | Stored Project Swap article | 50,745 characters; complete local body, not padded text. |
| Extraction warning | GitHub Copilot SDK for Java capture | 216-character author bio saved instead of the article; deliberately retained as a bad-extraction case. |
| Evidence / annotation success | Unavailable | Both tables are empty. Empty-state fixtures are provided, not fabricated success states. |
| Home timeline | 22 actual reading entries | Unshifted dates, two capture-day groups; current three-day window is empty. |

The bundle has **10 entities, 9 concepts, 16 recommended works and 22 events**. Graph scenarios use explicit node/edge subsets; the bundle includes additional profile dependencies and edge-case records. `truncated=true` means further neighbours exist beyond the selected subgraph, not that an edge was invented.

## Provenance and safety

“Grounded” here means **traceable to an inspected local record**, not independently reverified on the public web today. Directory `checked_on=2026-09-24` remains a historical review date. A source URL is a locator, not proof of current employment or authorship.

The JSON contains allowlisted record snapshots and JSON-pointer references under `provenanceRecords`. Record hashes permit drift detection. Derived concept/work IDs reuse the existing Library implementation. The exported association IDs are fixture-local and never written into `entity_edges`.

No private feed, credentials, session settings, read/saved state or personal notes were exported. All 110 logical documents are marked `privacy_scope=public` but `rights_basis=private_review_required`: public accessibility is not a redistribution licence. Shared fixtures contain at most 240 characters per document; full short/long/error bodies live only in ignored `output/ui-data-grounding/reader-bodies.local.json` for **local** Reader validation. Do not upload that file to Make or publish it without a rights review. No external image or portrait was added.

For a cloud Make long-text exercise before rights review, use project-owned documentation as a separately labelled layout sample; do not disguise it as the captured research article. This delivery does not silently substitute such a sample for the real long Reader case.

## Reproduce and validate

From the repository root, using its existing Python dependencies:

```sh
python3 docs/context/ui-grounded-fixtures/build_fixtures.py \
  --db "$HOME/.local/share/getinformation/workbench/data/runtime.sqlite" \
  --observed-on 2026-10-04

python3 docs/context/ui-grounded-fixtures/validate_fixtures.py \
  --local-readers output/ui-data-grounding/reader-bodies.local.json \
  --receipt artifacts/runs/2026-10-04/ui-data-grounding/validation.json

python3 -m unittest discover -s docs/context/ui-grounded-fixtures -p 'test_*.py' -v
```

The exporter opens SQLite using `mode=ro` and `query_only`, under one read transaction. It does not instantiate `WorkbenchStore`, whose constructor would initialize runtime state. Re-exporting deliberately fails if real evidence/annotations have appeared, pending a public-field/privacy review. Snapshot files describe this audit date; regenerating later should use a new honest observation date and review changed counts.

Checks cover source pointers, record hashes, stable IDs, graph connectivity, chronology, missing facts, document-version correspondence, original/clean object checksums and local Reader bodies. They do **not** prove all captures are correctly extracted, all source assertions true, or Make visual behaviour correct.

### Verification result

The delivered snapshot passed **459 source-pointer checks**, all three graph-connectivity checks, all 22 event/version joins and all 3 local-body checksum checks. The 13 validator tests passed, including rejection cases for invented roles, changed rationale, ungrounded edges, retimed events and corrupted bodies. `contract.ts` passed a standalone strict TypeScript check. Internal Markdown links passed inspection.

The database file SHA-256 was identical before and after the final export/check run. Receipts are local, ignored files at `artifacts/runs/2026-10-04/ui-data-grounding/validation.json` and `checks.json`. No application-wide build, live API acceptance or Make screenshot acceptance is claimed by these checks.

### Exact delivery changes

The inventory below describes the original 2026-10-04 delivery. The subsequent
2026-10-05 contract pass is listed separately in [model-v0.1](model-v0.1/README.md).

All twelve files linked in **Deliverables** above are new files in `docs/context/ui-grounded-fixtures/`. The only existing file edited for this delivery is `docs/context/README.md`, which adds the fixed entry link. Additional local-only outputs are `output/ui-data-grounding/reader-bodies.local.json` and the two verification receipts above. Generated Python `__pycache__` is ignored and is not a deliverable. Nothing was committed or pushed in this task.

## Context continuity

The five requested context/authority documents were read before inspection. Remote documentation was fast-forwarded from `899a947` to `24e95c1` before the audit; no frontend/backend implementation changed during that sync. The current Make UI exposes a later exploratory Spatial Composition V0.4 discussion, so older “blank scaffold” notes are stale. This observation does not approve those visuals or override [Figma visual authority](../../architecture/figma-visual-source-of-truth.md).

Next data work, when separately authorized: bind existing events to resolved identities, repair extraction-quality failures, and build sourced profile claims. Do not solve these gaps by filling Make fields with plausible prose.
