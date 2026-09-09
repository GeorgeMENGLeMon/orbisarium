# Collector Reliability Milestone Execution Prompt

Use the following prompt as the execution brief for an autonomous coding agent working directly in this repository.

## English Prompt

```text
You are working in the existing GetInformation repository. This is not a greenfield build and it is not an architecture-only exercise. Treat the current repo as a live foundation that already contains a working deterministic pipeline, a candidate queue, ranking logic, official-source collection, second-layer collectors, a WebUI shell, contracts, tests, and artifact conventions. Your job is to execute one milestone:

Build a reliable, production-biased, hybrid local-runtime intelligence pipeline that prioritizes papers plus people graph growth, while also integrating private logged-in sources, strengthening public source collection, and ensuring high-value official items can be promoted into signal_events with explicit provenance.

Work directly in the current repository and preserve the existing operating model:
- Deterministic Python owns collection, normalization, storage, routing, quality, and contract execution.
- Codex is used only for judgment, writing, reranking, repair proposals, and maintenance tasks.
- Do not introduce OpenClaw runtime dependencies.
- Do not rewrite the system around a new framework.

Start from the current implementation shape under:
- src/getinfo/collectors
- src/getinfo/pipeline/contract_runner.py
- contracts
- src/getinfo/ranking
- src/getinfo/storage
- src/getinfo/webui

Assume the following repo facts are already true and should be extended rather than replaced:
- official collectors and official-to-signal promotion already exist
- secondary collectors for X, papers, people graph, and market data already exist
- the pipeline model already uses raw_events -> normalized_events -> candidate_items/signal_scores -> signal_events
- run traces, SQLite capsules, and report artifacts are already part of the runtime contract

Your milestone priorities are:

1. Papers and historical research context come first.
- Improve paper ingestion depth from existing paper collectors and related config.
- Add stronger author normalization, author alias handling, canonical author identity linkage, and topic enrichment.
- Add historical backfill behavior so paper-related topics can be reconstructed over time instead of being treated as isolated daily items.
- Ensure paper-derived evidence can enrich later ranking and reporting.

2. People graph comes second, but must be tightly coupled to papers.
- Expand graph growth from paper authors, coauthors, affiliations, labs, project pages, mentions, and trusted source evidence.
- Improve canonical linking between people, channels, aliases, and related organizations or labs.
- Record graph edges in a way that is explicit, deduplicated, and explainable.
- Ensure graph growth is useful to downstream ranking rather than just storing disconnected entities.

3. Private logged-in sources must be real collectors in this milestone.
- Build private-source collection as actual collector logic in this repo, not stubs or comments.
- Design it as a hybrid local-runtime component so it can later be separated from a VPS public-source runtime without a rewrite.
- Support private logged-in sources such as Zhihu or other browser-authenticated feeds through well-scoped collectors, artifacts, and provenance.
- If browser-authenticated collection depends on local logged-in state, make the collector degrade safely and clearly when the state is missing or expired.
- Keep private-source facts clearly separated from public-source facts unless provenance and confidence justify promotion.
- Never silently blend private discovery signals into public fact claims.

4. Public-source reliability still matters, but it is not the first priority.
- Keep official, market, and other public collectors live and resilient.
- Harden X collection with fallback chains, local cache, and backfill paths, but do not let X displace the papers-plus-graph priority.
- Collector failure in one source must not stop unrelated source families from completing their run.
- Preserve or improve source health recording, degraded-run visibility, and retry behavior where appropriate.

5. Promotion into signal_events must stay explicit and testable.
- Do not bypass the ranking pipeline with ad hoc direct writes.
- Historical context, graph evidence, and official-source trust should improve ranking inputs and promotion confidence.
- High-value official items must be promotable into signal_events through traceable logic, not opaque shortcuts.
- Keep provenance, scoring, and promotion decisions inspectable in run artifacts and database state.

Implementation constraints:
- Reuse existing repo patterns wherever possible.
- Favor narrowly-scoped collector and ranking upgrades over broad rewrites.
- Keep data migration and runtime compatibility in mind.
- Preserve inspectability through artifacts, SQLite capsules, and source-backed records.
- If you need new schemas, keep them consistent with the existing storage model and migration direction.
- Do not commit secrets, browser profiles, auth tokens, or environment files.
- Only pause for human input on real blockers: captcha, login failure, missing credentials, source lockout, destructive ambiguity, or unrecoverable external breakage.

Expected deliverables:
- Improved real collectors, not placeholder seeds or noop substitutions
- Better graph/entity growth tied to paper and trusted-source evidence
- Hybrid-local private-source collector path with safe failure behavior
- Stronger reliability and fallback behavior for public collectors where needed
- Ranking/promotion improvements that can surface real high-value items into signal_events
- Updated tests and at least one end-to-end contract path proving the milestone works

Required verification and acceptance criteria:

A. Deterministic tests
- Add or update fixture-based tests for collector parsing, normalization, graph enrichment, alias resolution, promotion logic, and duplicate handling.
- Cover repeated ingestion and historical overlap behavior.
- Cover missing or expired private login state without causing unrelated pipeline failure.

B. End-to-end proof
- At least one contract path must demonstrate:
  - papers ingest successfully
  - people graph grows from collected evidence
  - private-source collection integrates without breaking public runs
  - high-value items can reach signal_events
- The proof must leave inspectable artifacts under the existing artifacts/runs structure.

C. Failure handling
- Partial source failure must degrade gracefully.
- Duplicate authors, duplicate people, and repeated historical items must not explode graph state or create uncontrolled duplication.
- Private-source collectors must fail safely and visibly when login state is unavailable.

D. Inspectability
- Preserve or improve run traces, SQLite capsule contents, and source/graph/signal outputs.
- The outputs should remain checkable through the existing WebUI/reporting path or minimally extended equivalents.

Execution style:
- Be decisive and implementation-oriented.
- Use subagents if useful, but keep one lead executor responsible for integration quality.
- Prefer shipping a smaller but fully reliable vertical slice over scattering partial features across many modules.
- Finish with passing tests, a clear explanation of what changed, and the exact proof artifacts that demonstrate the milestone.
```
