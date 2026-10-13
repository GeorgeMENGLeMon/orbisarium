# Current Progress

Updated: 2026-10-13. Repository: [my-information-research-lab](https://github.com/GeorgeMENGLeMon/my-information-research-lab) (private).

## Checkpoint

- **Phase:** local dogfood before continuous monitoring; storage audit/legacy recovery now precede further collector expansion.
- **Latest working feature branch:** `codex/storage-legacy-recovery-v01`.
- **Latest verified implementation SHA:** [`21fbfdf02f51982a86346609becda7b315ede863`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/21fbfdf02f51982a86346609becda7b315ede863), pushed and remotely verified.
- **Draft PR:** [#2](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/2), stacked on `codex/collector-source-expansion-v02` at `a49dd456205cc138348336510312a752639fdf3f`. Parent [PR #1](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/1) remains Draft.
- **Main relationship:** the collector baseline is eleven commits ahead of `main`; this branch adds the scoped storage work. No main merge approved or performed.

The SHA above pins tested implementation, not this progress file's own documentation
commit. Use the feature branch or PR head to read this file and see subsequent
documentation-only updates; pin the implementation SHA when comparing code.

## Completed Capabilities

- Frozen research semantics, temporal assertions, evidence, questions/threads and offline read slice; GROUNDED/SYNTHETIC exports stay separate.
- Shared Application Services, read APIs, 21 controlled AI tools, approval policy and run/audit foundation.
- Existing Stream reading/annotations and Library grouped search, EntitySnapshot, LocalNeighborhood, relation/evidence/source navigation through real application APIs. Library research data is a prepared audited subset, not continuous live monitoring.
- Safe public transport and official HTML/feed/sitemap/Markdown discovery; versioned articles, dates, links/image metadata and isolated manual backfill.
- Collector V0.2: inactive OpenAI/person sources, profile/work discovery, bibliographic/GitHub/YouTube adapters, explained dedup, coverage and replay. Pilot: 21 usable captures, 7 readable-text sources, 65 inactive discoveries and 2 pending SignalViews; no canonical fact writes.
- Verified GitHub checkpointing, Draft PR and standing collaboration rules in [AGENTS.md](../../AGENTS.md).
- Storage/legacy pass: no-follow metadata measurement, bounded duplicate evidence, fresh isolated PostgreSQL restore matching all 142 source-table counts, two non-applied migration previews, eight public-safe knowledge entries and an offline collector recovery policy probe.

## Pending Work And Limitations

- **Live Collector acceptance: PARTIAL, 4/5.** Recent-paper exact-person identity still needs per-work evidence; one known paper/provider author cluster does not verify every later paper.
- OpenAI research/product-note bodies: 403; Semantic Scholar: 429; Karpathy robots policy unavailable; YouTube feed robots-excluded. Blocked is not inactive; metadata is not full text.
- Fresh captures are not yet a complete ongoing Library research ingestion flow. Contextual AI Session and user approval transport remain pending; AI/model integration is not claimed fully accepted here.
- No scheduling, production monitoring, broad crawling, cloud/model/paid API jobs, graph DB, automatic canonical writes or new UI design enabled.
- Raw receipts, articles, images, databases, private feeds and credentials remain local-only. Local artifact links in detailed reports are intentionally not GitHub downloads.
- Storage: ~2.24 GiB of test-file candidates, not approved deletion. Independent/off-host full-runtime recovery not proved; old worktrees contain uncommitted work and stay protected.
- Legacy article preview: 3,841 unresolved paths / 8 hash conflicts. No blanket import. All 16 recovered private questions stay ignored/local.
- Azure read-only inventory: student subscription Enabled, spending limit On, resources 0; current credit/expiry and free-offer eligibility still unverified. No cloud resources created.
- Offline discovery fixture bounds output, not arbitrary input processing memory; harden before production reuse. The probe is not an enabled scheduler.

## Verification

- Fresh final backend: **2,878 passed / 41 optional skips**; scoped regressions 100 passed, helper tests 25 passed. Four review findings fixed with eight RED-to-GREEN reproductions.
- Python compile, frontend TypeScript check, 85 local Markdown links, public legacy-record/privacy checks and exact SYNTHETIC fixture replay passed. Ruff unavailable; no dependency installed.
- Protected Workbench hash unchanged; 111 original versions and 111 representations present/hash-valid, zero orphan items. Frozen DTO/design packet hashes unchanged.
- Earlier Collector checkpoint: 2,853 backend passes, frontend 32 tests/build and zero-network archive replay. Those reports remain historical source-collection evidence, not today's new captures.
- Explicit staging allowlist and Gitleaks checks passed. Local validations do not imply GitHub CI, complete source coverage, cleanup approval or production monitoring acceptance.

## Next Engineering Task

Review the six test-output candidate groups, prove regeneration/recovery in the
existing retention flow and obtain exact action approval before cleanup. Establish
an independent recovery target, then resolve legacy path/hash gaps. After that,
resume the bounded recent-paper identity and one-source ingestion work. No timers.

## Read Next

- [Source index](getinformation-source-index.md) and [detailed handoff](getinformation-chat-handoff.md).
- [Storage/legacy measurements, cleanup gates, Azure cost/eligibility and collector policy](../operations/storage-and-legacy-recovery-v0.1.md).
- [Legacy Knowledge Index and recovered guides](legacy-recovery/README.md); [public-safe index](legacy-recovery/index.json).
- [Metadata-only audit](../../scripts/audit_local_storage.py), [offline recovery probe](../../scripts/simulate_collector_recovery.py) and [separate SYNTHETIC examples](../operations/fixtures/collector-recovery-v0.1.json).
- [Collector V0.2 coverage, acceptance gaps and changed files](openai-source-expansion-v0.2.md).
- [Official backfill](official-collector-backfill-v0.1.md) and [OpenAI/person exploration](openai-x-access-exploration-v0.1.md).
- [Library integration](library-integration-v0.1.md) and [Application/AI Tool foundation](application-tool-foundation-v0.1/README.md).
- [Manual inventory](../../config/collector-source-expansion-v0.2.json), [pilot](../../scripts/collect_source_expansion.py), [source adapters](../../src/getinfo/collectors/source_expansion_adapters.py), [host bridge](../../src/getinfo/application/collector_bridge.py).

For another ChatGPT conversation, use authorized GitHub access and fetch this path
with **ref `codex/storage-legacy-recovery-v01` or PR #2 head**, not default `main`.
Connected read access was tested; repository access is not granted by a push and
is not assumed to carry into every other conversation. Keep repository visibility private.
