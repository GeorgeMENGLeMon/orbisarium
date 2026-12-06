# Backend → UI Field Map

Scope and counts: [report](README.md). Paths below are relative to the repository; links open the implementation. “Implemented endpoint” is established by source inspection, not a claim that a server was running or a live request succeeded today.

## Actual data path

```text
config/people-registry.yaml + config/source-universe.yaml + source-atlas/catalog.jsonl
  -> wb_directory_records -> canonical entities
  -> workbench.library.projections -> targets / directory concepts / recommended works

public capture / historic import
  -> wb_items + raw_events + normalized_events
  -> source_document_records_v2 -> versions_v2 -> representations_v2 / passage anchors
  -> workbench Reader / Evidence / Annotation endpoints

separate generic FastAPI control-plane API
  -> RepositoryBackend -> only some resource projections implemented
```

The Workbench path is currently richer for this local dataset than generic graph/profile list routes. Do not attach Make directly to a guessed `/entities` or `/relationships` API.

## Field map

| UI concept | Actual storage/domain fields | Existing projection/API | Local availability and safe interpretation |
|---|---|---|---|
| **Entity** | `entities.id`, `entity_type`, `display_name`, `canonical_url`, `status`, `priority`, `trust_score`, `raw_json`, creation/update times | `GET /api/v1/workbench/library`; `targets/{entity_id}` → `identity.{id,name,kind,canonicalUrl}` | 140. ID is identity; same name or shared URL is not enough to merge. DB status/trust are not independent verification. Creation time is not birth/founding time. |
| **Person** | Canonical entity of type `person`; legacy `people`; `entity_profiles_v2.{education_json,employment_json,research_topics_json,papers_json,...}`; `entity_profile_claims_v2` | Workbench target plus directory. Generic `/api/v1/profiles/people/{id}` delegates to `ProfileService`; `/profiles/people` collection degrades in current repository backend. | 52 canonical people, 0 legacy people, 0 V2 profiles/claims. Rich biography, current role and education are not populated. `Entry.entities[].role` is an **event role**, not a job title. |
| **Lab** | Canonical `lab`, `team`, `research_group`, `organization`, `department`, etc.; legacy `labs.{entity_id,parent_org_entity_id,name,website_url,research_areas_json}` / `organizations` | Library `category=labs` groups several kinds; target detail retains kind. Generic organizations detail exists. | 33 labs, 15 teams, 24 university groups; legacy labs/organizations empty. Do not flatten a seminar/community into a lab or infer a parent from a shared URL. |
| **Work** | `publications.{id,entity_id,title,canonical_url,pdf_url,venue,published_at,doi,arxiv_id}` and `projects` exist; **current** Library instead derives links from directory `artifact` and `more` | `GET /api/v1/workbench/library/works`; fields `id,name,url,workType,relation,eventId,targetIds,conceptIds,reviews` | 113 URL-deduplicated recommendations, 0 publications/projects. Includes homepages, publication indexes and repositories, not 113 papers. `relation=recommended_reading` is not authorship. A matching readable URL may attach a local event. |
| **Concept** | `research_topics` exists; current projection uses `payload_json.topics[]` | `GET /api/v1/workbench/library/concepts`; `id,name,basis,targetIds,labels,targetCount,workCount` | 111 directory labels; 0 `research_topics`. IDs hash whitespace-normalized, casefolded labels. No automatic semantic synonym merge. Work topic associations originate from the recommending target, not a content classifier. |
| **Event** | `raw_events` → `normalized_events`; reader projection `wb_items.{id,url,title,author,source_id,source_label,document_id,version_id,published_at,captured_at,origin,entities_json,analysis_json}`; `event_entities` role links | `GET /api/v1/workbench/timeline`; `/events/{event_id}`; frontend `Entry` / `ReaderEntry` | 110 reader entries; only 10 explicit entity-role links. A capture is not necessarily a research announcement: section/index pages are also stored. Timeline SQL sorts capture time descending, then ID ascending. Publication time must remain separately nullable. |
| **Source** | `sources.{id,name,type,platform,status,tier,parent_person_id,collector,raw_json}`; directory channels; `wb_source_health.{source_id,status,last_success,last_attempt,result}` | Generic `/api/v1/sources`; Workbench `/sources` manual-refresh list; target `channels` | 70 registered sources, but only 3 manual-refresh health records. Directory channels are not all active collectors. `unverified`, `tracked_source`, last-success and registration status have different meanings. Source display label may differ from article title. |
| **DocumentVersion** | `source_document_records_v2` identifies logical document; `versions_v2.{id,document_id,version_number,content_sha256,semantic_sha256,object_path,content_type,byte_count,capture_method,captured_at,privacy_scope,rights_basis}`; `representations_v2` binds cleaned body to original version | Generic `/api/v1/sources/documents/{id}` returns versions; Workbench reader returns current `documentId,versionId,contentHash,bodyHash,body,bodyStatus` | 110 logical documents / 111 original versions / 111 representations. Original hash and cleaned body hash are different contracts. Audit checked the current 110 referenced originals/representations, not all historical versions. No local object path should become a public URL. |
| **Relationship** | `entity_edges.{id,from_entity_id,to_entity_id,edge_type,confidence,evidence_url,evidence_event_id,raw_json,first_seen_at,last_seen_at}`; profile claims have separate validity fields | Generic `/api/v1/graph` and `/graph/{node_id}` routes exist, but RepositoryBackend currently returns degraded/unsupported graph projection. Library has directional/topic associations, not a factual graph API. | **0 entity edges.** `first_seen_at` is observation time, not relationship start date. Fixture graph edges are explicitly catalogue-derived similarity associations. No employment, collaboration, authorship, hypothesis or numeric confidence is fabricated. |
| **Evidence** | `evidence_spans.{id,document_id,chunk_id,block_id,normalized_event_id,claim_type,claim_text,quote_text,confidence,raw_json,created_at}`; version-bound passage anchors; `topic_evidence` separate | `GET /api/v1/workbench/events/{id}/evidence`: `claims`, source excerpt, `status` | **0 spans**. Exact source URL + version + original hash + quote-in-body are required to display `source_bound`; this is still not independent corroboration. The first 500 body characters are an excerpt, not a verified claim. Passage anchors alone do not satisfy the gate. |
| **Activity** | Domain changes can be `EntityProfile.recent_changes`, research/event records; local acquisition operations are `wb_jobs.{id,kind,status,created_at,updated_at,results}` and source health | Workbench `/jobs` and `/sources`; target profile `activity` is linked reading entries | 2 acquisition jobs, not 2 scientific developments. No general “role changed / work added / source changed” event ledger is populated. Do not fabricate September activity dates to fill a profile. |
| **Annotation** | `wb_annotations.{id,event_id,document_id,version_id,body_hash,block_id,start_offset,end_offset,quote_text,note,created_at,updated_at}` | GET/POST `/events/{id}/annotations`; PATCH/DELETE `/annotations/{id}`; `AnnotatedSource` | **0 current annotations**, but implemented persistence/validation. Offsets are UTF-16 code units within one semantic paragraph/heading block; `line:N` identifies Markdown source start line. Cross-block ranges rejected. Version/body mismatch makes annotation stale, not silently moved. |

## Implementation references

- [Frontend types and client](../../../webui/src/api/workbench.ts), [App](../../../webui/src/app/App.tsx), [Library](../../../webui/src/features/library/LibraryWorkspace.tsx), [TargetProfile](../../../webui/src/features/targets/TargetProfile.tsx).
- [EvidencePanel](../../../webui/src/features/reader/EvidencePanel.tsx), [AnnotatedSource](../../../webui/src/features/reader/AnnotatedSource.tsx). Current profile uses an initial, not an invented portrait.
- [Workbench routes](../../../src/getinfo/workbench/app.py), [reader/store](../../../src/getinfo/workbench/store.py), [directory importer/projections](../../../src/getinfo/workbench/library.py).
- [Storage schema](../../../src/getinfo/storage/schema.sql), [migrations](../../../src/getinfo/storage/migrations/), [profile domain](../../../src/getinfo/sources/models.py), [ProfileService](../../../src/getinfo/sources/profiles.py), [document repository](../../../src/getinfo/source_documents/repository.py).
- [Generic API schemas](../../../src/getinfo/api/schemas.py), [generic routes](../../../src/getinfo/api/routes/). See the backend implementation path recorded in the missing-data report for degraded graph behaviour.

## Migration and runtime boundary

Local `schema_migrations` records versions **1–28**. Workbench `wb_*` tables and the directory table are additionally created by local runtime initialization; they are not evidence of a newly migrated unified graph schema. The audit bypassed all initialization and read SQLite directly. No PostgreSQL/VPS state was queried.

Both generic API and Workbench paths use `/api/v1`, but they are not interchangeable projections. The offline contract deliberately excludes API sessions, pagination cursors, read state and write commands. Linking a Make value to a similarly named backend field is not sufficient; its semantic role, provenance and real population must also match.
