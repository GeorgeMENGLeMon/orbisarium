# Current Make Fields: Real, Demo, Missing

Checked 2026-10-04. Make file: [High-fidelity prototype plan](https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan).

## What was actually inspected

The Figma connector returned a file manifest, including `src/data/demo.ts`, `src/state/AppState.tsx`, `TargetProfile.tsx`, `LibraryInspector.tsx`, `LibraryGraph.tsx`, Reader and Stream components. **A resource link is not a source-code read.** The in-app browser timed out. A read through the Figma desktop accessibility interface exposed the full current `TargetProfile.tsx` source and a rendered Shunyu Yao inspector, plus the current Make discussion up to “Spatial Composition V0.4”.

The complete `demo.ts`, Reader and graph source payloads could not be reliably retrieved in this pass: file-tree interaction became inconsistent (`elementHasNoFrame` / `noWindowsAvailable`). Consequently this is an exact map of the observed profile fields and a bounded audit of the visible/demo contract, **not a claim to have audited every current Make data literal**. A source export of `src/data/demo.ts` and `src/state/AppState.tsx` is the remaining input for a byte-level full audit. No Make prompt was sent and no design/code edit was requested.

Old repository statements that Make is a blank scaffold or still at a pre-amendment plan are no longer current. Make chat claims of successful builds were visible, but were not independently rerun here and are not production acceptance evidence.

## Directly observed profile field mapping

`TargetProfile.tsx` imports `ENTITY_MAP` from `../../data/demo` and resolves `state.selectedNodeId`. This proves a **demo-backed consumer**, not an API integration.

| Make field | Backend equivalent | Current data classification / binding rule |
|---|---|---|
| `entity.name` | `entities.display_name` | Real equivalent, populated. Bind by canonical ID, not fuzzy name. |
| `entity.initial` | Derived from display name | Presentation-only derivation; may use actual name initial, never a generated portrait. |
| `entity.portrait.{src,alt}` | No dedicated populated portrait model found in the inspected local path | Optional Make slot; no grounded portrait supplied. Omit. A URL alone would still need source/rights information. |
| `currentRole.value` | Profile claim / employment entry could carry a role | Domain capability only; no local claims. Do not map event `official_source` role into this field. |
| `currentOrganization.value` | `EntityProfile.current_affiliation` and affiliation claims | Domain capability only; empty locally. Do not derive from `discovery_path`, a paper coauthor or a shared homepage. |
| `researchIdentity.value` or fallback `identityTags` | Research-topic list / claims; directory `topics` is a weaker editorial basis | No direct identity sentence. Can render directory labels explicitly as such; do not manufacture a professional self-description. |
| `description` | No biographical description in current Workbench target DTO | Demo prose is ungrounded as a biography. `whyTracked` answers why **we follow**, not who the person officially is. Keep those sections distinct. |
| `externalLinks[].{label,url}` | `channels[].{type,url}`; identity URL | Real channel equivalents exist. Use actual available channels; a label such as Google Scholar without a URL is not a sourced channel. |
| `researchDirections[]` | Directory-derived `concepts` / profile topics | Populated for 100/140 targets. Labels are curated research directions, not a complete research programme. |
| `careerTimeline[].{period,organization,role,sourceUrl}` | Profile claims plus validity interval and evidence | No populated local values. Do not use entity created/updated dates as career dates. |
| `education[].{period,institution,detail,sourceUrl}` | `EntityProfile.education` / `education_json` | Schema slot exists, but currently 0 profiles. Source-bearing structured conversion still needed. |
| `representativeWorks[].{title,url,venue,year}` | Publications can supply these; Library recommendations have only title/URL/type/review | Current data supports **Recommended reading**, not an authored/representative bibliography. Venue/year remain null; do not parse a year from a URL and claim publication year. |
| `openQuestions[]` | Directory `questions` / profile unresolved claims | Real equivalents. Catalogue review questions are not authored statements by the target. |

The profile source conditionally omits empty career, education, works and questions sections. That behaviour is compatible with sparse grounded data. There is no reason to fill those arrays merely to preserve the height of a demo layout.

## Visible Shunyu Yao comparison

The current rendered inspector showed:

- an About description, “Agents · reasoning · tool use · planning”;
- “SEP 28 New local event linked”, “SEP 24 Recommended work added”, “SEP 19 Source channel changed”, “SEP 12 Research direction updated”;
- “Google Scholar · Homepage · GitHub” as source labels;
- generic questions about current affiliation and relationship types.

The actual `person_shunyu_yao` directory record contains **one X URL**, no identity URL, no topic array, no recommended works and no linked local events. It does contain the editorial follow rationale: “ReAct, tool use, agent trajectories, self-reflection, and reliable agent workflows.”

Therefore the inspector dates/activities and three channel labels must be treated as **prototype/demo data with no local backing**, not synced progress. The biography and direction wording may be plausible but is not a verified profile claim. The fixture retains the real sparse record rather than borrowing the demo's richer values.

## Other surfaces: equivalent capability is not equivalent data

| Surface / demo concept | Existing equivalent | Audit conclusion |
|---|---|---|
| Event title / source / timestamp | `wb_items` title, source label, nullable publication and capture timestamps | Real. The 22-event fixture retains original IDs/times. Current Make literal titles and timestamps were not exhaustively read; do not auto-approve them. |
| Selected node/event, pane widths, positions | React state / persisted UI settings | UI state only; not research facts. Do not export the user's existing saved/read history. |
| Graph x/y, ring, force distance | Rendering calculations | Synthetic **geometry** is appropriate and independent of provenance. Must not become numeric research confidence. |
| Factual/similarity/hypothesis graph edge | `entity_edges` plus a future typed relationship projection; current directory associations | 0 factual edges locally. Export only traceable directory associations. A dashed demo edge between real people still cannot be presented as a discovered similarity without a basis. |
| “Why connected?” evidence | Edge evidence URL/event or directory reference | Fixture associations link to directory records, not independent corroborating papers. |
| Reader paragraphs | Current clean representation + original version/hash | Real bodies available. Render untrusted Markdown safely; excerpt-only shared fixture is not a full document. |
| Grounded/verified badge | `EvidenceReport.status=source_bound` after strict checks | No local positive claim cases; never map body presence or catalogue `deep_reviewed` to Grounded. |
| Highlight / Note | `wb_annotations`, block and UTF-16 offsets, document version/body hash | Implemented storage, 0 saved records. Any prefilled demo highlights are synthetic until exact anchors are provided. |
| Recent activity / Operations | Linked reader entries vs local acquisition jobs | Keep separate datasets. One does not manufacture the other. |

## Safe next integration boundary

Consume [fixtures.json](fixtures.json) through the [offline contract](contract.md), selecting a scenario by ID. Keep Make layout/physics/state untouched. An explicit adapter may reshape field names, but must retain nulls, timestamps, canonical IDs and provenance. It must not convert recommendations into authorship, catalogue association into employment, or empty evidence into success.

This task delivered the data boundary only; it did not install an adapter into Make or the production frontend.
