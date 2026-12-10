# Orbisarium application · Agent instructions

Read the [repository agreement](../AGENTS.md) and [milestone handoff](../HANDOFF.md) first.
Paths and commands below are relative to `app/`. For WebUI work, also read
[webui/AGENTS.md](webui/AGENTS.md). The Python package still uses `getinfo`.

## Operating Model

- Orbisarium is an independent, agent-native research workbench. Codex is its
  first replaceable investigator runtime, not the owner of its knowledge/state.
- Agents choose investigation steps and tools within an explicit task. Deterministic
  Python enforces authorization, budgets, storage, provenance and quality gates.
- Reuse Application Services/ResearchTools across UI and agents; do not introduce
  OpenClaw, arbitrary shell/SQL tools or autonomous canonical writes.
- The default product is the lean local Workbench and bounded discovery/opportunity
  proposals, not the legacy multi-expert/experiment chain. Actual GPU/code experiments
  belong in external ChatGPT/Codex workspaces; do not revive legacy execution as a
  product dependency. Timers need separate approval.
- Use `python -m getinfo.core` for the installed read/handoff bundle. Keep legacy
  experiment/operations routes out of the Workbench API profile. Optional PDF/media
  dependencies must not become mandatory for ordinary HTML reading.
- No new native execution session is authorized for Lean V0.1 acceptance; verify
  saved results, permission rejection and explicit Markdown handoff only.
- Consult `docs/operations/automation-registry.md` before scheduling. One periodic
  responsibility has one approved owner; retained definitions are not enabled-state
  evidence. Continue may reuse only a compatible, journal-bound native session;
  every product run retains fresh audit, permissions, budgets and explicit review.

### Legacy Report Pipeline Scope

The following production/report pipeline rules apply when that legacy pipeline is
explicitly requested. They do not require the manual agent-native investigator to
run `research_expansion.mine`, experiments or a fixed expert sequence. Its source
integrity, stored analysis, explicit uncertainty and approval boundaries still apply.

- Daily production jobs must not mutate production config directly.
- Repair jobs must write proposal artifacts or worktree branches first.
- Formal intelligence reports must be analysis-first: create or read an `analysis_artifact`
  before rendering the final note. Renderers format analysis; they do not invent it.
- Top research items should pass through `research_expansion.mine` so lab strategy,
  paper lineage, reproduction plan, insight mining, and next exploration tasks are explicit.
- Valuable signals must not be analyzed as isolated articles/posts. Use the contextual
  excavation gate to pull author/lab history, adjacent topics, paper lineage, graph context,
  and cross-source validation before synthesis.
- Private logged-in sources such as Zhihu/X are personal interest sensors and graph
  expansion triggers. Use the policy in `docs/architecture/private-source-web-clipper-and-person-graph.md`:
  capture expanded originals locally, export to StudyOS dropzone, and create verified
  multi-channel person/source tasks instead of treating private feed text as public fact.
- For legacy reports, read the [architecture guide](docs/architecture/analysis-first-render-harness.md).
  The old workspace supplied `.codex/skills/getinfo-analysis-first-writer/SKILL.md`.
  This repository does not include it. If it is missing, report that gap and leave
  any steps that depend on its instructions pending. Do not guess those steps.
- Older Adaptive Intelligence Graph V2 material is historical design context;
  current frozen research-intelligence/UI contracts take precedence.



## Work / GitHub / ChatGPT Collaboration

For substantial Work tasks:

- Before editing, check Git status, the worktree and upstream. Resolve the PR base and head (or intended target and task branch) to commits and run `git merge-base --is-ancestor <base-sha> <head-sha>` to check whether the head contains the target tip. If they have diverged, inspect the merge base and confirm the intended baseline before continuing.
- Read the [engineering baseline](docs/context/getinformation-chat-handoff.md#book-current-state) and [takeover protocol](docs/context/getinformation-chat-handoff.md#takeover). Check dated claims against the requested revision.
- Use the appropriate feature branch and preserve unrelated/user changes. Branch from the verified implementation baseline, not an outdated `main`.
- Run relevant tests and review an explicit staging allowlist for secrets, private data, databases, caches and downloaded bodies before committing coherent verified changes.
- Push at meaningful milestones and task completion, without force-pushing. Avoid unnecessary commits for trivial changes.
- When the engineering baseline changes, update §0.4 of the reference book. From `app/`, run `python3 scripts/sync_reference_book.py` followed by `python3 scripts/sync_reference_book.py --check`. Review the generated progress and system map. Record the tested revision separately from the PR head. Keep task details on the PR.
- Create or update a PR when appropriate; keep incomplete features Draft. Report the exact remote branch, commit SHA and PR URL.
- Verify the remote ref and intended files after pushing before claiming GitHub synchronization. If access/push fails, report the local checkpoint and blocker honestly.
- Never automatically merge into `main`, change repository visibility, or publish sensitive/local-only artifacts. Private-repository access must be separately available to the receiving ChatGPT conversation; include an explicit branch/ref in the handoff.

## Conversation / Handoff Context

- Historical precedent: [attempts and lessons](docs/history/getinformation-attempts-and-lessons.md) is HISTORICAL / NON-NORMATIVE / NOT CURRENT AUTHORITY. Consult only relevant sections for precedent, failure investigation or deliberate comparison; do not make it mandatory default reading or inject the whole document into Agent context. Current requirements, active code, approved contracts and current decisions take precedence; reassess an old idea before reuse.

- For GetInformation product-design, Figma, Figma Make, or long-running WebUI continuation work, read `docs/context/getinformation-chat-handoff.md` before proposing changes.
- Use [Orbisarium.md](../Orbisarium.md) for product scope and the [engineering reference book](docs/context/getinformation-chat-handoff.md#master-start) for implementation and evidence. Preserve protected Chat passages. Historical appendices do not authorize execution. Follow the linked Figma and architecture specifications for approved decisions.
- When a meaningful design/Make/implementation checkpoint is approved, refresh the reference book and source index so a new chat can resume without reconstructing the discussion from memory.

## Document Writing and Visuals

- Architecture/system-design/data-flow/lifecycle documentation is document-first: explain modules, data, calls, exceptions and permissions completely, then include the smallest meaningful figure set. Small unrelated edits need no new diagram.
- Figures must preserve implementation/prototype/adopted/proposed status, exact version/evidence identity and significant failure/return paths. Trace depicted modules and relations to prose and implementation; no inferred graph edges or invented API calls.
- Preserve editable sources and verified SVG/PNG alongside the owning document. Reuse the installed shared Visual Authoring workflow and existing project style; do not fork or concurrently edit the shared Skill. Consult the [figure inventory and impact map](docs/architecture/reading-architecture.md#figure-maintenance) when relevant code/contracts change, rerender affected figures and inspect their actual document embedding; lexical/hash checks are not semantic certification.
- For documents and reader-facing reports, follow the [text-first visual-authoring agreement](docs/context/getinformation-chat-handoff.md#document-visual-authoring). Text must independently explain all substantive content; figures supplement rather than replace explanations, definitions, assumptions, formulas, evidence and limitations.
- Proactively use component-based rich text, icon-led sections, columns, connected architecture views, vertical steps, diagrams and figures where they improve understanding. Match the content and reading task; do not impose decorative cards or a figure quota.
- Preserve editable component/diagram sources. For Markdown delivery, export the relevant bounded component or figure as a portable SVG or PNG and embed it with a relative path, useful alt text and caption. Retain a link to the editable/interactive original when relevant.
- Use genuine text/shape SVG for suitable vector figures; use PNG when complex browser layout or host support makes it the safer fallback. Do not present raster-in-SVG wrappers or `foreignObject`-dependent HTML as portable vector output. Keep ordinary prose native and do not turn whole documents into images.
- Check text completeness with figures removed, then verify actual exports and their Markdown embedding for content, legibility, clipping, connectors, fonts, contrast and source-version consistency. Mark untested hosts explicitly; do not claim a policy update implements or retrofits an export pipeline. This is document authoring, not permission to alter Approved Figma or the product UI.

## Figma Visual Authority

- Before any GetInformation WebUI visual/layout change, read `docs/architecture/figma-visual-source-of-truth.md`.
- The approved Figma page `07 — Approved Visual Spec` is the visual source of truth for Stream and Library. Work/Codex must not silently reinterpret approved spacing, layout, hierarchy, borders, density, typography, pane widths, or motion.
- If engineering constraints require a visible deviation, update/approve the Figma design first, then implement it. Do not let implementation-side convenience redefine the product visual without prior design approval.

## Safety

- Never commit secrets, `.env`, `auth.json`, rclone credentials, database dumps, or run capsules.
- Treat `~/.codex/auth.json` as a password.
- X official API and Grok/xAI are out of P0 unless a new key passes preflight.
- Brave search discoveries enter candidate queues, not active sources.
- Disposable-test review is not approval: keep original retention classes visible,
  require replay/hash/scope evidence and exact user approval. Never apply the
  proposed exception to unique/private/production state or independent backups.

## Verification

- Prefer fixture tests before live network checks.
- Every run must leave a trace under `artifacts/runs/<date>/<run_id>/`.
- Every report item must preserve source URL and provenance.
