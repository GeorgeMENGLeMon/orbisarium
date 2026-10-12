# Current Progress

Updated: 2026-10-12. Repository: [my-information-research-lab](https://github.com/GeorgeMENGLeMon/my-information-research-lab) (private).

## Checkpoint

- **Phase:** local dogfood, read-only Library integration and bounded real-source collector acceptance; before continuous monitoring.
- **Latest working feature branch:** `codex/collector-source-expansion-v02`.
- **Latest verified implementation SHA:** [`e393a0c1a59861a4ecfd1992efbafded4ea86a42`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/e393a0c1a59861a4ecfd1992efbafded4ea86a42), pushed and remotely verified.
- **Draft PR:** [#1](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/1), base `codex/library-integration-v01` at `6c2dffe1c2ac4ffa4bab56986d2b316bfca26af3`.
- **Main relationship:** that baseline is eight commits ahead of `main`; the collector branch builds on it, not on outdated `main`. No merge approved or performed.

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

## Pending Work And Limitations

- **Live Collector acceptance: PARTIAL, 4/5.** Recent-paper exact-person identity still needs per-work evidence; one known paper/provider author cluster does not verify every later paper.
- OpenAI research/product-note bodies: 403; Semantic Scholar: 429; Karpathy robots policy unavailable; YouTube feed robots-excluded. Blocked is not inactive; metadata is not full text.
- Fresh captures are not yet a complete ongoing Library research ingestion flow. Contextual AI Session and user approval transport remain pending; AI/model integration is not claimed fully accepted here.
- No scheduling, production monitoring, broad crawling, cloud/model/paid API jobs, graph DB, automatic canonical writes or new UI design enabled.
- Raw receipts, articles, images, databases, private feeds and credentials remain local-only. Local artifact links in detailed reports are intentionally not GitHub downloads.

## Verification

- Fresh checkpoint backend run: **2,853 passed / 41 optional skips**.
- Frontend: **32 tests passed**, TypeScript check and production build passed; no frontend files changed by this collector checkpoint.
- Frozen export/type checks: 329 provenance pointers, 185 object refs, 100 revision refs; no dangling refs.
- Source archive: 29 transport originals, 21 DocumentVersions, 838 provenance records; integrity, zero-network replay and unchanged live Workbench DB hash verified.
- Explicit staged-path/credential review passed; three invalid-credential URL rejection fixtures are synthetic tests, not secrets. These are local validations, not GitHub CI or complete live-source coverage.

## Next Engineering Task

Corroborate one recent paper's exact tracked-author identity from per-work primary
evidence. Then connect one approved manual capture/proposal to the existing
research read flow, preserving review, version and evidence boundaries. Do not
start broad monitoring or reopen frozen architecture.

## Read Next

- [Source index](getinformation-source-index.md) and [detailed handoff](getinformation-chat-handoff.md).
- [Collector V0.2 coverage, acceptance gaps and changed files](openai-source-expansion-v0.2.md).
- [Official backfill](official-collector-backfill-v0.1.md) and [OpenAI/person exploration](openai-x-access-exploration-v0.1.md).
- [Library integration](library-integration-v0.1.md) and [Application/AI Tool foundation](application-tool-foundation-v0.1/README.md).
- [Manual inventory](../../config/collector-source-expansion-v0.2.json), [pilot](../../scripts/collect_source_expansion.py), [source adapters](../../src/getinfo/collectors/source_expansion_adapters.py), [host bridge](../../src/getinfo/application/collector_bridge.py).

For another ChatGPT conversation, use authorized GitHub access and fetch this path
with **ref `codex/collector-source-expansion-v02` or PR #1 head**, not default `main`.
Connected read access was tested; repository access is not granted by a push and
is not assumed to carry into every other conversation. Keep repository visibility private.
