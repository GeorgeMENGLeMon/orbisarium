# GetInformation Implementation Backlog

This backlog lists the parts that are directionally designed but not yet fully specified or
implemented. It should be used as the planning entry point before adding new modules.

## P0: Data Ingestion and Event Quality

- Real collectors
  - RSSHub X timeline collector
  - FxEmbed/FxTwitter JSON resolver
  - Brave Search backfill collector
  - official blog RSS/sitemap/HTML collector
  - GitHub releases/watchlist collector
  - arXiv / Semantic Scholar / OpenAlex collector
  - YouTube RSS / HN / linux.do / V2EX / Zhihu collectors
  - developer events / changelog collector for Google Cloud, Cloudflare, Azure AI, AWS Bedrock, NVIDIA, Hugging Face, GitHub, Vercel
  - lab news / seminar / course-page collectors for MIT, CMU, Stanford, Berkeley and related labs
- Collector output protocol
  - common `raw_events` payload shape
  - provenance fields
  - artifact writing rules
  - retry, rate limit, and failure policy
  - top-K full-text budget for logged-in browser sources
- Normalization and dedupe
  - canonical URL rules
  - X/Fx/Readwise mirror equivalence
  - paper/blog/repo clustering
  - title/author/published_at/content extraction
  - content fingerprint algorithms by event type
- Quality gates
  - source URL required
  - X-only claims marked as `commentary_source`
  - duplicate-rate threshold
  - disabled provider enforcement
  - copyright and quote limit checks
  - social draft provenance and public-safety checks

## P0: Runtime Truth and Migration

- Postgres production store
  - migration tool choice
  - Postgres JSONB schema conversion
  - SQLite capsule subset/export rules
  - local dry-run versus production DB config
- Backup and restore
  - `backup.sh`
  - `restore.sh`
  - `pg_dump` schedule
  - rclone archive layout
  - secrets exclusion policy
  - backup integrity check
- VPS deployment hardening
  - preflight script coverage
  - service health checks
  - timer install/enable script
  - log retention policy
  - virtual display/noVNC path for manual login on VPS when a source needs browser auth

## P1: Intelligence Layer

- Entity resolver
  - dual-write `people` into `entities`
  - canonical ID rules for person/org/lab/project/paper
  - alias merge and conflict handling
  - same-name person disambiguation
  - candidate entity promotion criteria
- SourceManager lifecycle
  - `record_source_run`
  - `update_source_health`
  - `add_candidate_source`
  - `degrade_source`
  - `pause_source`
  - promotion notes
  - source adoption/noise score
  - cooldown/backoff policy
  - source-group routing by `frontier_ai_labs`, `developer_events`, `forums`, `zhihu`
- V2 scoring operators
  - freshness time decay
  - Bayesian source/person confidence
  - Wilson lower bound leaderboards
  - Personalized PageRank
  - BM25 / embedding relevance
  - MMR diversity rerank
  - learned ranker from feedback

## P1: Output Products

- Report writer pipeline
  - signal selection rules
  - section-level item allocation
  - accepted/shortlisted mixing policy
  - Markdown/HTML artifact writing
  - `report_outputs` persistence
  - source-link and feedback-command rendering
  - `Opportunity Watch` section for events, hackathons, grants, webinars, and deadlines
- AI Daily Brief
  - final information architecture: high-density, importance-layered page
  - item count and section layout
  - urgency/severity treatment
  - learning follow-up hooks
  - top 3-5 summary image generation
  - Vertex AI provider preflight
- Learning Path
  - topic-trigger rules
  - prerequisite extraction
  - reading and practice sequence generation
- Social Daily Draft
  - copyright gate
  - public tone profile
  - WeChat/Feishu review queue
  - no automatic publishing

## P2: Human Interface and Evolution

- Web UI / heartbeat
  - dashboard pages for runs, signals, sources, candidates, reports
  - auth strategy: Tailscale, Basic Auth, or Cloudflare Tunnel
  - heartbeat endpoint
  - feedback endpoint
- Notifications
  - Feishu bot webhook
  - failed-run alerts
  - high-confidence breaking signal alerts
  - daily/weekly summary delivery
  - deadline reminders for developer events and application windows
- Codex supervisor hardening
  - output schemas
  - JSON parsing and writeback for rerank results
  - `codex_runs` persistence
  - prompt template versioning
  - timeout/retry policy
  - repair proposal branches
- Skill factory
  - repo-local `.codex/skills/getinfo-*`
  - skill candidate generation
  - promotion eval
  - changelog notes
  - human approval workflow
