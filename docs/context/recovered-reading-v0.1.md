# Recovered Research Reading V0.1

Updated: 2026-10-16. Local-only reading intake, not canonical knowledge promotion.

## User-visible Result

The installed Workbench now has 151 timeline records (123 retained + 28 recovery
documents). Its new reading guide opens five historical trails and their stored
source companions, four model analyses, two old reports, private question appendix,
canary records and recovery receipts in the existing Reader. No pane/CSS/Figma
redesign, new navigation or frozen DTO/schema change was needed.

All 28 documents have `private` DocumentVersions. Publication dates remain unknown
at intake; the new capture date means local import, not publication or fresh news.
Original recovered input bytes/hashes remain separate from derived reading text.
Packet provenance retains original record IDs, source-file hashes and, for the
five excerpts, exact digest line ranges. Missing PDF bytes and experiment artifacts
are not regenerated. Two missing historical Linux receipt links are displayed as
unavailable, not followed or presented as recovered evidence.

The five trails cover Kernel-agent workflows, A-SR, AV-AIVAT, auditable research
artifacts and a mislabeled provenance canary. They preserve the existing distinction
between source statements, historical model interpretation, unreplicated results
and synthetic engineering tests. See the existing
[public-safe source summaries](legacy-recovery/research-sample-v0.2.md).

## Implementation And Boundaries

- [Operator intake](../../scripts/import_recovered_reading.py) defaults to preview,
  requires an existing isolated workspace and stops if its server lock is held.
  Apply requires a fresh hash-verified local rollback clone. This is not independent
  off-host recovery or deletion authorization.
- [Reading adapter](../../src/getinfo/workbench/recovered.py) preflights the complete
  explicit file/hash allowlist, rejects symlinks, escapes, unsupported links and
  changed packet identities, and imports only reading records. Same-packet retry
  deduplicates; partially completed operational failures remain separately reported.
- Existing [Workbench storage](../../src/getinfo/workbench/store.py) preserves raw
  bytes and clean representations. Recovery requires private scope, creates no
  entity links, assertions, questions, hypotheses or verified Signals, and does not
  attach old interpretations as fresh article analyses.
- Local `?event=...` links select the existing Reader, including outside the first
  timeline page. External links retain existing behavior; private files are not
  mounted as static paths. Public investigation material tools reject private versions.
- Original protected Workbench DB hash, installed canonical research-state hash
  and existing annotation remain unchanged. Installed reading DB changes are the
  explicitly requested local intake and ordinary reading state.

## Investigation Timeout

Profiling one existing investigation took 18.82 seconds: 303 complete journal
loads parsed unrelated multi-megabyte audit payloads. The
[journal adapter](../../src/getinfo/research_slice/journal.py) now filters by dossier,
record type and exact key in SQL before decoding, retaining original sequence,
append-only conflict/rollback semantics and independent returned objects. No new
cache, graph store, schema, migration or relaxed verification was introduced.

Installed HTTP checks across three retained investigations, three requests each,
returned full drafts/materials in approximately 0.12-0.29 seconds. This is a
measurement of the current local corpus, not an unbounded-scale performance promise.

## Validation And Private Artifacts

Final full backend: 2,999 passed /44 optional skips (three existing warnings).
Focused journal/intake: 17 passed. Frontend: 43 passed, type/build pass; browser:
24 passed across four widths. Independent bounded code review found no P1/P2 blocker.

Actual acceptance checks cover 28 private readable documents, 92 resolving local
links, original bytes/hashes, unchanged canonical state and explicit missing
attachments. Browser checks traverse guide -> trail -> exact stored source ->
reload, without opening another tab. Current final suite results are maintained in
[current progress](current-progress.md), not inferred from the fixture checks.

Private input/reading packet: `artifacts/recovery/research-reader-v01/packet/`.
Private apply/rollback/deployment/latency/screenshots:
`artifacts/runs/2026-10-16/recovered-reading-v01/`.
Neither packet, database, private text, raw report, screenshots nor rollback data
is published to GitHub. The source importer and tests contain synthetic examples only.

## New Cleanup Readiness

A separate read-only inspection covered the remaining backend and two worker test
trees. It nominated 4,641 conditional files totaling 103,931,904 allocated bytes
(99.12 MiB), not the entire roughly 2.28 GiB backend tree. Uncertain databases,
private/negative/failure evidence, backups, shared files, links and directories remain
held. Exact per-file actions, hashes, risks, reconstructed reproduction commands and
dependencies are in the private `cleanup/` packet beside the recovery reading packet.

Fresh exact-scope regeneration and approval are still missing: execution-ready,
approved and reclaimed bytes are all zero. The completed earlier LC-T1-T6 approval
does not apply. No cleanup was executed, requested as an immediate action, or added
to App/Agent tools.

No model calls, native investigation sessions, source collection, scheduling,
cloud/GPU resources, canonical promotion or main merge were started.
