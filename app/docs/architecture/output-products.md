# GetInformation Output Products

## Summary

GetInformation is not a single daily report generator. It is a multi-output intelligence system.
The same source graph and signal events can produce private briefings, learning paths, weekly
reviews, lab/admissions investigations, and public-facing drafts.

Default decisions:

- First priority: `AI Daily Brief` and `Learning Path`.
- Default formats: Markdown and HTML.
- Social media and WeChat outputs are drafts that require human approval.
- WebUI and StudyOS are reading/export targets, not the source of runtime truth.

## Product Catalog

The product registry lives in `config/output-products.yaml`.

| Product | Audience | Cadence | Publish Policy | Purpose |
| --- | --- | --- | --- | --- |
| `ai_daily_brief` | George private | daily | private auto | Quickly understand new AI research, tools, labs, and community signals |
| `learning_path` | George private | weekly or topic-triggered | private auto | Turn signals into a study sequence with prerequisites and tasks |
| `weekly_review` | George private | weekly | private auto | Summarize trends, graph changes, source health, and next watchlist |
| `lab_survey` | George private | monthly or on demand | private auto | Investigate labs, faculty, recent papers, projects, and admissions signals |
| `social_daily_draft` | public | daily draft | human approval required | Draft WeChat/social posts with source links and copyright checks |
| `deep_dive` | private or public draft | on demand | human approval required | Explain one important topic, paper, lab, or tool in depth |
| `resource_digest` | private or public draft | weekly | human approval required | Curate high-quality courses, tutorials, papers, and tools |

## Shared Data Flow

```text
raw_events
-> normalized_events
-> event_entities / entity_edges
-> signal_events
-> output product selection
-> report_outputs
-> artifacts: Markdown + HTML
-> publication_queue when external publishing is requested
```

All output products must preserve source URLs and entity links. A report item without source
provenance should fail quality checks.

## Product Rules

### AI Daily Brief

Goal: help George rapidly understand what happened and why it matters.

Inputs:

- high-scoring `signal_events`
- P0/P1 source health
- relevant entities and graph edges

Default reading mode:

- high-density intelligence page
- importance-layered organization
- every item includes `read`, `track`, `deep_dive`, and `ignore` actions

Default sections:

- executive radar
- today top 3-5
- importance layers
- research frontier
- tools workflow
- people graph
- labs and institutions
- learning hooks
- watchlist
- feedback actions

Top 3-5 visual summary:

- Generate one summary image for the `today top 3-5` section.
- Preferred provider chain: Vertex AI Gemini only.
- Preferred model setting: `gemini-3.1-pro-preview`.
- Style profile: `hand_drawn_cartoon_infographic` for daily briefs and `chalkboard_infographic` for weekly/knowledge summaries, derived from the OpenClaw report image spec. Keep 1200x1600 vertical layout, 3-5 core signal cards, Branch activity, KPI stats, and 1-2 action prompts. `signal_terminal_infographic` remains an optional variant, not the default.
- The generated image is private by default; public/social reuse requires human review.

### Learning Path

Goal: convert new signals into learning progress.

Inputs:

- recent high-value signals
- entities for topics, people, labs, projects, and papers
- prior StudyOS-friendly outputs when available

Default sections:

- topic map
- prerequisites
- reading order
- hands-on tasks
- key people and labs
- next questions

### Weekly Review

Goal: build strategic memory and reduce daily noise.

Inputs:

- week's signal clusters
- source health
- people/lab graph changes
- rejected and adopted signals

Default sections:

- week thesis
- trend clusters
- people graph changes
- source health
- next week watchlist

### Lab and Admissions Survey

Goal: investigate labs, institutions, faculty, research fit, and admissions opportunities.

Inputs:

- lab entities
- people and affiliation edges
- recent publications
- project repos
- admissions/career pages

Default sections:

- lab profile
- faculty map
- recent papers
- open projects
- admissions signals
- fit analysis

### Social Daily Draft

Goal: create publishable public drafts without skipping review.

Rules:

- always `draft_requires_human_approval`
- preserve source links
- include copyright check
- avoid unsupported claims
- avoid quoting long copyrighted passages
- convert X-only claims into commentary, not fact

Target channels:

- WeChat official account draft
- Feishu review
- future social media adapters

## Storage

The schema adds:

- `content_products`: registered output products.
- `report_outputs`: generated product instances.
- `publication_queue`: external draft/review/publish queue.
- `learning_paths`: structured learning path metadata.

Markdown and HTML files should be stored as `artifacts` and linked from `report_outputs`.

## Implementation Notes

Initial renderer:

- `getinfo.reporting.products` loads product definitions.
- `getinfo.reporting.render` renders Markdown and HTML from structured `ReportItem`s.

Later Codex writer integration should:

1. select a product from `output-products.yaml`
2. gather relevant `signal_events`
3. call Codex writer with product rules
4. render Markdown and HTML
5. write `report_outputs`
6. enqueue `publication_queue` only for external channels
