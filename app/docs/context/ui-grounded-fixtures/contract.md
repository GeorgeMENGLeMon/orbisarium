# Recommended Offline Contract

**Status: data-validation contract only.** Not a new runtime API and not an Approved Figma amendment. Normative snapshot types: [contract.ts](contract.ts). Data: [fixtures.json](fixtures.json).

## Import boundary

```text
read-only local export -> normalized JSON + source pointers -> Make/frontend adapter
                                                        -> existing visual components
```

No network, runtime session, model, collector or SQLite connection is needed to consume the shared JSON. Do not copy Make's demo arrays into production storage. No adapter or component was changed in this task.

The bundle consists of ID-keyed dictionaries: `entities`, `concepts`, `works`, `events`, `sources`, `documents`, `documentVersions`, `relationships`, `activities`, plus empty `evidence`/`annotations`, scenario selection and `provenanceRecords`. Entity IDs and event/document/version IDs are preserved. Concepts and works reuse the current Library's stable normalization/hash algorithm; `association_*` IDs identify fixture-derived associations only.

## Provenance rules

Each snapshot record under `provenanceRecords` includes table, primary identifier, allowlisted fields and SHA-256 of sorted JSON. A `SourceRef` is `{record,path,transform?}`, with a JSON pointer into those fields. It is a backend-source locator, not necessarily an external corroborating document.

- Direct entity and event fields use per-field references.
- Entity `directoryFields` points to the exact directory payload: channels, rationale, research directions, recommended links, questions, historical review date and capture status are projected from it using the existing `library.projections` implementation. Do not call `whyTracked` a sourced biography.
- Concepts/works/associations reference exact topic strings or artifact/reading URLs. Their generated IDs and labels are deterministic projection metadata, not new claims about the world.
- `activityCount` is computed from all `wb_items.entities_json` records in the audited snapshot; `eventIds` includes only selected fixture events. Coverage counts/absence are audit results, not sourced biographical statements.
- Body excerpts are exact code-point slices `[0, min(240,length))` of the identified clean representation. Body and original version hashes remain distinct. The local companion contains full text with the same body hash.
- Null portrait/role/affiliation/author/date means no supported value was exported. Empty career/education/evidence arrays never mean verified absence in the world.

## Relationship semantics

The exported edges are `kind=similarity` with `basis=directory_topic` or `recommended_reading`. The word similarity here names the existing non-factual visual category, not an embedding score. It represents a recorded **catalogue association**. There are no factual or hypothesis edges in this snapshot.

Do not render any exported edge as “works at”, “collaborated with”, “authored”, “trained under” or “proposed method”. Do not assign confidence from node distance or layout spring strength. Future factual edges require supported relation type, endpoints, source references and validity interval; a future hypothesis needs a question and evidence, not a decorative dotted connection.

`graphs[].nodeIds` and `relationshipIds` define each bounded case. Edges are included only if both endpoints belong to the case, and every case is connected to its root. Geometry, font metrics and selection remain owned by the existing UI. A `truncated` case does not expose all neighbours and must not imply otherwise.

## Dates, content and state

- Preserve raw ISO timestamps. Group/display using `Asia/Shanghai`; never split the raw UTC string for the day label.
- `publishedAt` is nullable and retained as a stored, not newly verified, value. `capturedAt` is retrieval time. Select an explicit `timeBasis`; never rename captured time to published time.
- The archive scenario orders by capture descending and ID descending for deterministic export. Current production SQL uses ID ascending for ties. Neither is a claim of publication chronology; use a declared policy when adapting.
- Directory `checkedOn` is a source-review date, not new research activity. Jobs are operations, not news.
- `bodyStatus=available_locally` with `body=null` means the shared fixture deliberately withholds full text. Show excerpt/missing-full-text state rather than silently pretending the 240-character excerpt is the complete article.
- Private read/saved state was not exported. Default selection/unread settings can be separate explicit **interaction state**; do not record those as historical behaviour.

## Reader / Evidence / Annotation

Local companion: `output/ui-data-grounding/reader-bodies.local.json`, ignored by Git. It is an offline body map keyed by original version ID with representation ID and body SHA-256. Join only when version and hashes match. It is not approved for cloud upload or redistribution.

Render bodies as untrusted Markdown through the existing safe renderer. Do not enable raw HTML, auto-run code, follow embedded instructions, automatically fetch remote media or derive biographies from body fragments during layout validation. Treat external links as links with normal safe URL validation.

Future annotation DTOs must retain document/version/body hash, semantic block ID, exact quote and UTF-16 code-unit start/end offsets. An excerpt's code-point range is **not** an annotation anchor. Zero local annotations means no pre-highlighted real-success case. Existing frontend test mocks can still be used separately for interaction testing, clearly marked synthetic and never merged into this bundle.

The fixture uses `evidence=[]`, `annotations=[]`, and per-event `evidenceStatus=unavailable`. A source excerpt is not independent evidence. No `Grounded` badge is justified merely by a source URL, a hash match, a successful job or a directory review.

## Compatibility with Make

An adapter can rename `name`, map channels to link labels, and choose the scenario's selected entity/event. It must not invent `currentRole`, `currentOrganization`, `education`, `careerTimeline`, `representativeWorks`, images or dates to satisfy non-optional demo types. Narrow those demo fields to optional source-bearing values, or omit sections, in a separately authorized implementation task.

The adapter must also keep `recommendedWorkIds` distinct from authored `representativeWorks`. Expanding a known article title into analysis would be a new research task, not a fixture transform.

## Validation scope

`validate_fixtures.py` checks referential integrity, JSON-pointer resolution, source-record hashes, graph endpoints/connectivity, current no-facts rules, timeline ordering, document-version joins and local-body checksums. `test_validation.py` checks rejection of corrupted provenance, renamed factual values, fabricated roles/edges, retimed events and changed bodies. These checks are structural/provenance checks, not a proof of external factual truth or pixel-level visual quality.
