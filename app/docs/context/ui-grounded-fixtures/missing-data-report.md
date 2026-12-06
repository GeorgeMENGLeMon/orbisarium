# Missing Data and Implementation Boundaries

## Bind now

- Canonical identity ID/name/kind and available official/declared channel URLs.
- Directory rationale, review date/status, questions, topic labels and recommended reading, retaining their editorial basis.
- Stored article title, source URL/label, separate capture/publication timestamps, exact document/version identifiers and verified object hashes.
- Local source health and acquisition job status, clearly separate from research activity.
- Empty evidence, annotation and profile-history states, without success badges.

## Cannot honestly fill yet

| Missing / weak area | Evidence from this snapshot | Required before presenting as factual |
|---|---|---|
| Rich careers, affiliations, education, positions | 0 V2 profiles and profile claims; directory discovery path is not employment evidence | Source-bound claims with dated provenance, current/historical distinction and unresolved-conflict handling. |
| Portraits / logos | No dedicated populated, source/rights-bearing portrait field in the inspected Workbench contract | Traceable asset source, allowed use and appropriate identity mapping. Initials are presentation fallback, not a data gap to fill with AI images. |
| Authored bibliography / representative works | 0 publications/projects; 113 recommended links, including indexes/homepages | Bibliographic identity and authorship proof. Keep catalogue recommendations separately typed. |
| Factual graph | `entity_edges=0`; generic graph routes exist but projection is degraded/unsupported | Populate and expose source-bearing relations. Do not import Make simulation edges as domain facts. |
| Verified claim evidence | `evidence_spans=0`; passage anchors exist but are merely anchors | Quote, source URL, original hash and current version must all match. Independent verification requires more than that. |
| Existing annotation success case | `wb_annotations=0` | A genuine saved annotation or a separately declared synthetic interaction test; not a historical user note invented in these fixtures. |
| Fully resolved same-name pair | 0 normalized duplicate names | Two distinct records with identity evidence; current Hao Zhang warning supplies only one person. |
| Today's new material | Latest capture Sep 27; audit Oct 4 | A future explicitly authorized capture. Do not backdate/retime archives or restart collectors for this task. |
| Target-linked activity | 139/140 targets have none; 100/110 events have no entity array | Resolve/bind already stored events with evidence; keep source official/author/mention roles separate. |
| Analysis | No `wb_items.analysis_json` | Version/hash-bound analysis, separately authorized model use; no generated summary added here. |
| Capture quality | Author-bio-only body and navigation-contaminated title observed | Extraction quality review independent of HTTP success and checksum integrity. |
| Complete Make literal audit | Full current `demo.ts` / state source not obtained | Export/read those files and diff their exact fields/values against the fixture contract. Do not mark all demo content audited. |

## Backend routes that should not be mistaken for completed integration

[RepositoryBackend](../../../src/getinfo/api/dependencies.py) supplies concrete generic collection projections for sources and operations; other collections return degraded results. Profile detail delegates to `ProfileService`, but its graph section explicitly reports that profile graph projection is not exposed. A generic graph route declaration is not a populated graph service. Workbench Library routes are a separate implemented read-model path.

The actual production frontend lives in `webui/`, imports its Workbench API client, and renders directory profiles. Make has a separate `src/` tree consuming `data/demo`. Similar component names do not imply shared data, shared persistence or a live backend connection.

## Recommended next contracts, not implementation this round

1. Preserve `unknown`/`unavailable`/`withheld` separately. A null current employer is not an assertion of unemployment; an omitted body for rights is not a failed fetch.
2. Separate domain facts, directory associations, editorial rationale, rendering geometry and local user state. These cannot share a single blanket `verified` flag.
3. Add source-bearing structured claims before filling biography sections. Keep validity time and observation/review time distinct.
4. Carry pagination/coverage metadata for profile events and graph neighbours. A fixture's 22 events and selected graph are samples, not exhaustive histories.
5. Create a true entity-bound event projection before automatic person timeline nodes. Public source labels alone are insufficient identity resolution.
6. Gate positive evidence/annotation UI on exact versioned anchors. Keep original hash, cleaned body hash and offsets explicit.
7. Treat the fixture adapter as an offline boundary. Do not couple Make to API keys, production cookies, localhost write sessions or the database.

This report proposes no migration, collector deployment, automated profile enrichment or visual redesign. All such work remains separately scoped.
