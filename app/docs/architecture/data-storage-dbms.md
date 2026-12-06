# GetInformation Data Storage and DBMS Design

## Summary

GetInformation should not store information as disconnected articles. It should store a replayable
intelligence graph:

```text
sources -> raw_events -> normalized_events -> signal_events -> reports
             |                 |
             v                 v
          artifacts        entities / entity_edges
```

Postgres is the long-term DBMS. SQLite is a per-run capsule and local cache. JSONL is the audit and
replay layer. Markdown/HTML is the human and agent readable layer.

## What We Store

### Entities

Use `entities` for long-lived things:

- `person`
- `organization`
- `lab`
- `project`
- `publication`
- `dataset`
- `benchmark`
- `course`
- `product`
- `market`

Typed detail tables such as `publications`, `projects`, `organizations`, and `labs` hold fields that
only make sense for that entity type. This keeps the graph generic while preserving useful typed
queries.

### Sources and Channels

Use `sources` for collection entry points and `entity_channels` for entity-owned channels.

Examples:

- Karpathy's X account
- Simon Willison's blog
- OpenAI News
- Stanford AI Lab publication page
- GitHub repo releases
- YouTube channel RSS

The current legacy `people`, `person_channels`, and `person_edges` tables remain for P0
compatibility. New implementation should gradually dual-write people into `entities` and X/blog/etc.
into `entity_channels`.

### Events

Use event tables for collected information:

- `raw_events`: what was fetched, with original payload and provenance.
- `normalized_events`: canonical URL, fingerprint, extracted entities, and cleaned metadata.
- `signal_events`: scored and routed items that may enter reports.
- `event_entities`: many-to-many links between events and entities with roles.

### Graph Edges

Use `entity_edges` for durable relationships:

- `works_at`
- `worked_at`
- `coauthor`
- `mentions`
- `quotes`
- `reposts`
- `maintains`
- `published_by`
- `implements`
- `cites`
- `affiliated_with`

Every edge should carry confidence and evidence. If the evidence came from a collected event, store
`evidence_event_id`; if it came from a stable page, store `evidence_url`.

### Artifacts

Use `artifacts` for large or replayable files:

- raw HTML
- raw JSON
- PDF snapshots
- screenshots
- SQLite run capsules
- generated Markdown/HTML reports
- Codex JSONL traces

The DB stores artifact metadata and URI. The object itself stays on disk or S3-compatible storage.

## Redundancy Policy

Some redundancy is intentional and healthy:

- `raw_events.raw_json` preserves the original evidence even after parsing logic changes.
- `normalized_events.normalized_json` stores parser output so reports can be reproduced.
- `entities.raw_json` preserves source-specific metadata without schema churn.
- `run.sqlite` duplicates a subset of Postgres so a run can be copied and debugged offline.
- JSONL traces duplicate run status so the system remains inspectable even when DB access fails.

Avoid harmful redundancy:

- Do not store the same relationship only as text in multiple places; write one `entity_edges` row.
- Do not make reports the only place where a fact exists; facts must link back to events and sources.
- Do not copy large raw HTML/PDF into Postgres; put it in artifacts and store the URI.
- Do not let config YAML and Postgres drift silently. YAML is registry seed truth; Postgres is runtime truth.

## DBMS Design

### Production

Use Postgres as the main DBMS:

- Strong concurrent writes for collectors and Codex jobs.
- JSONB-compatible modeling through `raw_json` fields.
- Good indexing for status, timestamps, fingerprints, and graph edges.
- Easy migration to managed Postgres on GCP, Azure, Supabase, Neon, or DigitalOcean.

Recommended production shape:

```text
Postgres container or managed Postgres
  + pg_dump daily
  + rclone archive sync
  + run capsules in artifacts/runs
```

### Per-Run Capsules

Every contract run creates:

```text
artifacts/runs/YYYY-MM-DD/<run_id>/run.sqlite
artifacts/runs/YYYY-MM-DD/<run_id>/trace.jsonl
artifacts/runs/YYYY-MM-DD/<run_id>/summary.json
```

The SQLite capsule is not the global truth. It is a portable snapshot for debugging, replay, and
handoff to another agent.

### Future Postgres Improvements

When moving beyond P0:

- Convert `raw_json` fields to `JSONB` in Postgres migrations.
- Add GIN indexes on important JSONB fields.
- Add full-text indexes for titles and cleaned text.
- Consider `pgvector` only after stable event/entity extraction exists.
- Keep graph traversal in SQL first; add a graph DB only if Postgres edge queries become a real bottleneck.

## Update Flow

1. Registry YAML seeds sources, people, and graph seeds.
2. Collectors create `raw_events` and artifact files.
3. Normalizers create `normalized_events` and `event_entities`.
4. Entity resolver upserts `entities`, `entity_aliases`, and `entity_channels`.
5. Relationship extractor upserts `entity_edges`.
6. Router creates `signal_events`.
7. Report writer creates Markdown/HTML artifacts.
8. Quality gate writes `quality_reports`.
9. SourceManager updates `source_health`.

## Entity Linking Rules

Use stable IDs:

```text
person_andrej_karpathy
org_openai
lab_bair
paper_<hash-or-external-id>
project_<owner_repo>
```

Link by IDs, not by display names. Display names can change; IDs should not.

Minimum evidence rule:

- X-only claims can create low-confidence edges.
- Blog, paper, GitHub, or official pages can create higher-confidence edges.
- Promotion to `active` requires an explicit promotion note.
