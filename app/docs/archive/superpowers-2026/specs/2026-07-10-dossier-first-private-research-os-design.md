# Dossier-First Private Frontier Research OS

Date: 2026-07-10
Status: approved design, pending implementation plan
Primary user: George
Initial runtime: Mac local private-source node + Azure VPS public/research node

## 1. Product Definition

GetInformation is a private frontier research operating system. It is not a news
aggregator, crawler dashboard, generic RAG application, or automated article writer.

Its purpose is to continuously transform changes in the world into:

- durable research context;
- better questions and research taste;
- evidence-backed hypotheses and forecasts;
- reproducible experiments and implementation work;
- personal learning, project, and research opportunities;
- readable outputs in StudyOS, HTML, Markdown, and the system dashboard.

The initial domains are AI, computer science, research, papers, laboratories,
developer opportunities, finance, policy, and technology. Domain support must remain
open-ended because important developments cross legal, financial, geopolitical,
organizational, scientific, and engineering boundaries.

The key success criterion is not how many pages the system collects. It is whether the
system helps the user understand an important development earlier, connect it to prior
knowledge, formulate a useful hypothesis, and take a concrete learning, research, or
experimental action.

### 1.1 Longevity Covenant

GetInformation is intended to accompany the user for years rather than optimize for a
single release cycle. Its long-term contract is:

- preserve institutional memory without freezing old conclusions;
- periodically re-evaluate dossiers, forecasts, sources, methods, and benchmarks;
- version every model route, prompt, rubric, schema, research operator, and renderer;
- keep migrations and compatibility adapters so data survives changes in tools and vendors;
- separate durable concepts from temporary model/provider implementations;
- record failures, reversals, superseded beliefs, and negative experimental results;
- maintain a technology radar that watches new models, tools, research methods, storage
  systems, and agent architectures for possible adoption;
- evaluate proposed upgrades on Golden Dossiers and canaries before promotion;
- make every automated change inspectable, reversible, and attributable;
- preserve user sovereignty over privacy, research direction, publication, spending, and
  destructive actions.

The system should become more capable as models and methods improve, but it must never
depend on one vendor, one VPS, one model family, one database service, or one output format.
Its durable asset is the accumulated evidence, research graph, evaluation history, personal
research taste, and reproducible experimental record.

## 2. Core Object: Research Dossier

The primary object is a living `ResearchDossier`, not a daily report or isolated signal.

```text
ResearchDossier
├── identity and research thesis
├── source documents, chunks, screenshots, papers, and code
├── claims, evidence spans, uncertainty, and contradictions
├── timeline and historical lineage
├── people, labs, organizations, projects, markets, and policy graph
├── question tree and exploration history
├── mechanisms, primers, and paper walkthroughs
├── novelty gaps, method transfers, and opportunity vectors
├── hypotheses and forecast ledger
├── experiment blueprints, runs, metrics, and decisions
├── learning, implementation, and project actions
└── rendered views and StudyOS links
```

A daily brief is a delta view over active dossiers. A Research Brief is a coherent
snapshot of one or more dossiers. Neither is a separate source of truth.

## 3. System Architecture

```mermaid
flowchart LR
    S["Sensing Plane\ncollect and discover"] --> E["Evidence Plane\nclean, preserve, ground"]
    E --> D["Research Dossier\nliving research state"]
    D --> I["Investigation Loop\nquestion, search, critique, re-search"]
    I --> D
    D --> X["Experiment Loop\nhypothesis, run, metric, decision"]
    X --> D
    D --> F["Foresight Layer\ntrajectory, weak signal, forecast, opportunity"]
    F --> D
    D --> O["Output Plane\nDashboard, HTML, Markdown, StudyOS"]
    D --> V["Evolution Loop\nmeasure and improve the system"]
    V --> S
    V --> I
    V --> X
```

### 3.1 Sensing Plane

Discovers and collects official releases, blogs, papers, code, research people, labs,
developer programs, competitions, X, Zhihu, communities, market data, policy, finance,
and user-curated resources. X and Zhihu are channels and personal-interest sensors, not
the research objects themselves.

### 3.2 Evidence Plane

Preserves originals, produces clean documents and chunks, recovers media and structure,
deduplicates entities, and records provenance and privacy. It must not promote shallow
metadata or failed captures into deep research.

### 3.3 Investigation Loop

Runs multi-round research:

```text
question
-> search/retrieve
-> read source documents
-> extract claims and mechanisms
-> identify gaps and contradictions
-> generate follow-up questions
-> re-search
-> skeptical critique
-> synthesis or explicit blocked state
```

Stopping is governed by evidence gain, unresolved critical gaps, contradiction coverage,
budget, and convergence. Repeating the same seed for several rounds is not research.

### 3.4 Experiment Loop

Compiles hypotheses into deterministic tests, code experiments, reproductions, ablations,
benchmarks, or external-compute jobs. Every run preserves the baseline, candidate,
environment, metric, result, and keep/revert/revise decision.

### 3.5 Evolution Loop

Improves collectors, prompts, context policies, research operators, renderers, and skills
only when a candidate improves a defined metric on a benchmark or canary set. Files,
fixtures, or proposal artifacts merely existing do not count as improvement.

## 4. Curated Source Universe and Entity Profiles

GetInformation maintains a large, diverse, continuously expanding source universe, but
it is not an unfiltered URL collection. The universe is an evidence-backed graph of
people, laboratories, universities, companies, publications, projects, communities,
events, policies, markets, and the channels through which they publish.

```mermaid
flowchart LR
    P["Person"] --> C["Channels\nblog, Scholar, GitHub, X, LinkedIn, talks"]
    P --> L["Lab and organization"]
    P --> W["Papers, code, projects"]
    L --> R["Research programs and resource allocation"]
    W --> T["Topics and method lineage"]
    C --> D["Versioned source documents"]
    D --> T
    T --> Q["Research Dossiers"]
```

### 4.1 Source Families

The universe supports, at minimum:

- official research-lab, company, university, department, and project websites;
- research, engineering, developer, product, safety, and policy blogs;
- arXiv, OpenReview, OpenAlex, Crossref, DBLP, ORCID, Semantic Scholar, Google Scholar
  discovery, conference proceedings, and laboratory publication pages;
- GitHub repositories, releases, maintainers, issues, discussions, and project websites;
- personal homepages, blogs, newsletters, public talks, podcasts, YouTube, X, LinkedIn,
  Zhihu, and other verified public channels;
- grants, patents, hiring pages, fellowships, competitions, developer programs, and events;
- SEC/exchange filings, investor relations, earnings calls, financial statements, central
  banks, policy and tax documents, investor letters, and licensed or user-authorized
  professional financial analysis;
- high-quality communities and commentary sources used for discovery, debugging signals,
  adoption evidence, contradictions, and practitioner experience.

Search engines and social platforms are discovery mechanisms. The canonical object is the
identified person, organization, publication, project, event, or claim.

### 4.2 Source Trust and Lifecycle

Source admission is vector-based rather than a single popularity score. The system records:

- identity confidence;
- provenance and authority;
- original versus derivative content;
- source uniqueness and information density;
- historical and research value;
- update reliability and capture health;
- noise, marketing, and manipulation risk;
- graph support and cross-source consistency;
- relevance to the user's research taste and active dossiers;
- access, privacy, and lawful capture scope.

Lifecycle states are:

```text
canonical_verified
high_trust_active
specialist_active
probation
candidate
quarantined
rejected
retired
```

An authenticated official feed or canonical publication endpoint may be activated after
identity and capture verification. A new person, blog, analyst, community, or social account
enters candidate/probation and needs either one strong canonical source plus a healthy
capture history or at least two independent high-trust signals. Marketing accounts,
fabricated identities, scraper farms, engagement bait, and low-value aggregation remain
quarantined or rejected.

The universe expands from high-quality graph edges: coauthors, citations, affiliations,
maintainers, invited talks, conference programs, lab membership, verified mentions,
portfolio companies, policy authors, and repeated expert attention. Expansion has a budget
and must preserve why each candidate was discovered.

### 4.3 Versioned Original Document Layer

The dashboard provides a private research reader for captured originals. It presents:

- cleaned readable text with headings, code, math, tables, links, images, and comments;
- exact source URL, author, publisher, capture time, content hash, capture method, and scope;
- original/raw snapshot toggle when the user has lawful or authorized access;
- version history and semantic diffs when a page changes;
- links from each passage to related people, papers, projects, claims, and dossiers;
- full-text search and stable passage anchors for citations and AI context receipts.

Original content is stored when the source license, public endpoint, API/RSS response, or
user-authorized private capture permits it. Restricted/paywalled material uses metadata,
citations, lawful excerpts, and a private local capture only when the user already has
access. The system does not bypass authentication, CAPTCHA, paywalls, or access controls.

Postgres stores document metadata and graph links. Object storage stores versioned original
payloads and media. The system preserves raw capture, clean representation, cleaner version,
and quality report separately so cleaning never destroys the source record.

### 4.4 Person, Lab, Organization, and Analyst Profiles

Every important entity has a living profile assembled from verified channels rather than a
single biography page.

A person profile includes:

- canonical identity, aliases, names, photo, public biography, and verification evidence;
- education, employment, lab, affiliation, and role timeline;
- research topics, long-term questions, methods, idea signatures, and position changes;
- papers, citations, code, projects, talks, courses, blogs, public posts, and interviews;
- coauthors, collaborators, mentors, students, teams, maintainers, and attention graph;
- recent changes, current likely research program, unresolved identity gaps, and why tracked;
- every known channel with verification, freshness, health, and source tier.

A lab or organization profile adds research programs, people movement, paper and benchmark
lineage, releases, repositories, hiring, partnerships, patents, grants, capital expenditure,
earnings commentary, and resource-allocation signals.

A financial specialist profile distinguishes filings and primary financial evidence from
analysis. Seeking Alpha authors, Wall Street analysts, independent researchers, and investor
letters are admitted only through demonstrated domain expertise, transparent reasoning,
historical quality, source citation, and low promotional noise. Price chatter, anonymous
engagement content, and recycled market summaries do not enter the high-trust set.

Profiles are private, personalized research views. They may include why the person matters
to the user, which knowledge prerequisites are needed, what to read first, and which active
dossiers or experiments connect to that person.

### 4.5 Coverage and Freshness

The source universe exposes coverage by entity, channel, domain, geography, language,
historical depth, and last successful capture. Update cadence is adaptive:

- minutes/hours for critical official releases and active tracked programs;
- daily for high-priority people, labs, repositories, markets, and developer opportunities;
- weekly for profile expansion, citation changes, affiliations, courses, and long-tail sources;
- monthly for historical backfill, identity reconciliation, retired sources, and coverage audit.

The system continuously proposes missing channels and emerging people, but promotion remains
governed. Breadth is valuable only when provenance, original access, and signal quality stay
visible.

### 4.6 Paper Atlas and Research Cartography

Every high-value paper receives a living `PaperAtlasArtifact`. It is not a decorative image
and not a one-time related-paper list. It is a versioned research map that explains where the
paper came from, what it changes, where it sits in the field, what followed it, and which
research openings remain.

```mermaid
flowchart LR
    A["Full paper, references, metadata, code"] --> B["Identity and claim resolution"]
    B --> C["Citation and semantic backfill"]
    C --> D["Lineage and competing-method analysis"]
    D --> E["Novelty delta and unresolved gaps"]
    E --> F["Paper Atlas Artifact"]
    F --> G["Interactive research map"]
    F --> H["Paper walkthrough"]
    F --> I["Experiment and invention paths"]
```

The atlas combines several relationship operators instead of relying on one citation tree:

- explicit citation, reference, follow-up, shared author, affiliation, dataset, benchmark,
  repository, and implementation relationships;
- bibliographic coupling and co-citation relationships;
- semantic similarity across problems, mechanisms, claims, methods, and failure modes;
- method-dependency relationships such as architecture, objective, data, training procedure,
  evaluation, and system component inheritance;
- contradiction, replication, negative-result, and benchmark-disagreement relationships;
- researcher, laboratory, talk, course, blog, and public-attention relationships;
- AI-proposed structural holes, method transfers, and future research branches.

Every node and edge carries a relationship type, evidence IDs, confidence, discovery method,
and version. Explicit bibliographic facts render as solid edges, computed relationships as
dashed edges, and AI hypotheses as dotted edges. A future opportunity can never be rendered
as an existing paper or established fact.

A single tree is insufficient because research has multiple inheritance. The default UI uses
a hybrid map:

```text
left: stable field -> subfield -> problem -> method taxonomy
center: multi-parent paper, method, people, lab, code, and benchmark graph
bottom: chronological development and turning points
right: focused paper walkthrough, novelty delta, evidence, experiments, and open questions
```

Users can switch between lineage tree, field landscape, timeline, method anatomy, comparison
matrix, people/lab overlay, experiment path, and opportunity map. The initial view is a focused
local neighborhood around one paper; the user can expand toward the full field without being
overwhelmed by thousands of nodes.

Factual maps are compiled deterministically from a structured graph specification and rendered
as interactive HTML/SVG. Image generation is reserved for explanatory architecture diagrams,
concept illustrations, visual summaries, and publication covers. Generated media is labeled,
versioned, and never used as factual evidence.

## 5. Frontier Foresight Layer

The system must do more than explain current information. It must use accumulated
evidence to investigate where important research and technology may be going.

```mermaid
flowchart TD
    A["Observed changes"] --> B["Trajectory model"]
    B --> C["Convergence and catalyst detection"]
    C --> D["Weak signals and opportunity vectors"]
    D --> E["Hypothesis and forecast ledger"]
    E --> F["Trigger monitoring"]
    F --> G["Research or build action"]
    G --> E
```

The layer contains:

- `FrontierMap`: active research programs, bottlenecks, resources, benchmarks, and labs.
- `TrajectoryModel`: what changed over 30, 90, 150 days and which direction is sustained.
- `ConvergenceDetector`: independent labs or fields moving toward a shared method or problem.
- `CatalystGraph`: papers, hires, releases, compute, policy, capital, and community adoption.
- `WeakSignalDetector`: low-frequency but high-trust changes that ordinary news ranking misses.
- `OpportunityVector`: a concrete research, learning, product, competition, or implementation opening.
- `HypothesisPortfolio`: competing explanations and research hypotheses with evidence and falsifiers.
- `ForecastLedger`: forecast, confidence range, horizon, triggers, disconfirming evidence, and outcome.
- `ActionCompiler`: converts a promising opportunity into research, learning, coding, or experiment tasks.

Foresight is not prophecy. Every forecast must expose uncertainty, evidence, time horizon,
triggers, and a falsification path. The system must keep and score failed predictions.

## 6. Learning from Frontier Thinkers

The system will not impersonate researchers or treat a persona prompt as expertise. It
will build evidence-backed public corpora from papers, talks, blogs, interviews, code,
courses, public discussions, and project history.

Each corpus yields `ResearchOperator` records:

- long-term questions;
- problem-selection criteria;
- favored abstractions and methods;
- experimental habits and evaluation standards;
- recurring objections and failure models;
- transitions in research direction;
- representative papers, code, talks, and collaborators.

Research operators are retrieved when relevant to a dossier. A neutral frontier baseline
is always generated. Multiple operators must produce different research objects, such as
an ablation grid, architecture alternative, experience loop, benchmark, minimal build, or
causal model. A critic rejects outputs that only change tone or vocabulary.

The initial expert corpora remain Karpathy, LeCun, Kaiming He, Shunyu Yao, Fei-Fei Li,
Sutton, Chollet, and Lilian Weng, but the mechanism applies to any verified researcher,
lab, engineer, investor, policy expert, or domain specialist.

## 7. Model-Agnostic Research Harness

The harness must let different models perform useful work without pretending that all
models have equal capabilities.

Every AI task is defined by:

```text
ResearchContract
ContextEnvelope
CapabilityRequirements
ToolPolicy
OutputSchema
EvaluationRubric
TraceReceipt
```

### 7.1 Model Driver

Every provider implements the same `ModelDriver` interface and declares:

- model and provider identity;
- reasoning tier;
- context and output limits;
- structured-output reliability;
- tool, search, code, browser, and multimodal capability;
- latency, cost, availability, and recent success rate;
- suitable roles such as extraction, search, invention, critic, or synthesis.

Routing uses capability requirements rather than hard-coded model names. The strongest
available model builds and periodically improves reference workflows, rubrics, examples,
and benchmark answers. Smaller models execute bounded tasks with stronger structure,
retrieval, verification, and escalation when needed.

### 7.2 Research Blackboard

All workers use a shared dossier blackboard. They receive a scoped context receipt and
return evidence references, claims, uncertainty, missing context, and task results. A
worker may request a child workflow, but only the orchestrator can allocate budget,
context, and tools. Independent context drift is not allowed.

### 7.3 Truthful Execution Semantics

Allowed terminal states include:

```text
completed_validated
completed_with_gaps
blocked_missing_evidence
blocked_model_unavailable
blocked_tool_unavailable
failed_quality_gate
deferred_budget
```

An AI fallback, missing model, one-source loop, parse repair, or synthetic renderer cannot
be recorded as completed research. No final report may contain synthetic fallback text.

### 7.4 Single-Model-First Cognitive Plane

The production design must work with one strong reasoning and multimodal model. Additional
models improve diversity and cost routing but are not required for correctness. When GPT-5.6
Pro is the only capable route, it runs distinct evidence-bound cognitive operations over the
same dossier blackboard:

```text
observe -> judge -> question -> search -> read -> connect -> hypothesize
-> act -> verify -> criticize -> revise -> learn -> observe
```

These are not persona prompts and do not pretend that one model is multiple independent minds.
Each operation has a different contract, evidence slice, tool policy, output schema, and critic,
while sharing canonical dossier state. The model may create child workflow requests, but the
orchestrator owns scope, context, tools, concurrency, budget, and stopping conditions.

The deterministic kernel still owns secrets, identity, hashes, transactions, provenance,
permissions, baselines, metrics, status transitions, rollback, and audit receipts. AI owns
semantic judgment: source value, unresolved questions, search strategy, hidden relationships,
hypotheses, experimental design, code changes inside sandboxes, critique, synthesis, priority,
and system-improvement proposals.

Interactive ChatGPT/Codex subscription capacity and unattended VPS model access are separate
execution surfaces. The harness therefore exposes capability ports rather than assuming that a
ChatGPT plan is an API. A run must report `blocked_model_unavailable` when no programmable route
can supply a required capability.

### 7.5 Multimodal Research Studio and Iterative Review

Multimodal evidence and outputs are first-class artifacts: paper figures, screenshots, charts,
tables, diagrams, audio or talk transcripts, generated visual explanations, and rendered UI
screenshots all remain connected to their dossier and evidence receipts.

No formal report, paper atlas, explanatory diagram, or control-console view is accepted from a
first draft. Every artifact follows a bounded evaluator-optimizer loop:

```mermaid
flowchart LR
    A["Structured evidence and intent"] --> B["Draft or render"]
    B --> C["Deterministic validation"]
    C --> D["High-reasoning semantic critic"]
    D --> E["Multimodal screenshot or visual critic"]
    E --> F{"Quality gate"}
    F -->|revise| B
    F -->|validated| G["Published dossier artifact"]
    F -->|blocked| H["Review queue with exact blockers"]
```

The default policy performs an initial draft plus at least two critic/revision passes, with a
configurable maximum of five. A pass may stop early only when every required rubric dimension
meets its threshold and no critical blocker remains. Reaching the iteration limit produces a
blocked or gap-bearing receipt, never a false success.

Text critics check evidence fidelity, mechanism depth, missing context, novelty, experiment
specificity, falsifiability, readability, and unsupported compression. Visual critics inspect
desktop, half-width, mobile, print, and exported-image screenshots for clipping, overlap,
illegible labels, misleading hierarchy, malformed graphs, citation mismatch, and generated-image
text errors. Generated images use multiple candidates when budget permits; selection and revision
receipts preserve prompts, model identity, source specification, checks, and rejection reasons.

While a deep investigation is running, a separate sensing lane continues to ingest frontier
signals. A high-priority `FrontierInterrupt` may rescore or pause work at a checkpoint without
discarding its state, preventing the user from becoming trapped in an obsolete investigation.

## 8. Control Console

The control console is an operational and research workbench, not a decorative SaaS
dashboard. The recommended implementation is a FastAPI JSON API plus a React/TypeScript
static frontend served by the VPS.

Primary views:

1. `Overview`: runtime health, current alerts, active dossiers, daily deltas, and budgets.
2. `Sources`: governed source universe, trust tiers, channels, capture health, and coverage gaps.
3. `Profiles`: people, labs, organizations, analysts, identity evidence, and historical timelines.
4. `Sensing`: collector activity, discoveries, source candidates, and private imports.
5. `Dossiers`: research maturity, priority, changes, unresolved questions, and next actions.
6. `Research Runs`: question tree, search rounds, context receipts, AI/tool traces, and critics.
7. `Knowledge Graph`: people, labs, papers, projects, methods, markets, and policy links.
8. `Paper Atlas`: lineage, landscape, timeline, method anatomy, comparisons, and opportunities.
9. `Experiments`: blueprints, sandboxes, baselines, metrics, results, and decisions.
10. `Foresight`: trajectories, convergence, weak signals, opportunities, and forecast ledger.
11. `Multimodal Review`: drafts, screenshots, generated candidates, critic rounds, and blockers.
12. `Outputs`: HTML, Markdown, StudyOS exports, publications, and delivery history.
13. `Agents`: model capability matrix, routing, failure rates, latency, cost, and quality.
14. `Operations`: VPS, Postgres, disk, queues, systemd, backups, retention, and restore state.
15. `Settings`: policies, budgets, model routes, privacy, source tiers, and renderer preferences.

Clicking an item opens its dossier workspace: thesis, evidence, timeline, graph, research
rounds, hypotheses, experiments, outputs, and actions appear in one consistent place.

The visual system uses the StudyOS reading fonts, restrained gray/black and light themes,
clear hierarchy, compact tables and timelines, muted signal colors, and very few rounded
containers. Every important UI change must pass desktop, half-width, and mobile visual QA.

## 9. Output Family

Renderers consume the same dossier snapshot and must preserve semantic parity.

- private Obsidian research note;
- portable Markdown report;
- professional HTML research article;
- daily and weekly dossier delta brief;
- paper walkthrough and lineage note;
- interactive Paper Atlas plus versioned SVG/PNG snapshots;
- generated explanatory diagrams with multimodal review receipts;
- experiment notebook and result report;
- person, lab, and research-program profile;
- learning path and implementation guide;
- interactive dashboard dossier view;
- later: PDF, slides, audio briefing, and reviewed public/social drafts.

The HTML format should resemble a restrained research journal or professional technical
magazine: readable typography, evidence media, interactive citations, timelines, graphs,
expandable originals, print mode, and responsive layouts. It must not become a marketing
landing page or a wall of cards.

## 10. StudyOS, Obsidian, Zotero, and GitHub Integration

### 10.1 StudyOS as the Durable Knowledge and Action Layer

GetInformation writes new material first to:

```text
StudyOS/_Inbox/GetInformation/
StudyOS/_Inbox/Dropzone/New/
```

After review or policy-based promotion, artifacts route to existing modules:

```text
Research/AI/...                    active research dossiers
Research/Papers/...                paper reading state and canonical links
Research/Research_Methods/...      reusable research methods
Research/Workspaces/Experiments/   experiment workspaces and results
Learning/...                       active learning paths
Project/AI_Workflow/...            harness and agent workflow research
Project/Tech_Finance_AI/...        finance/technology projects
_Wiki/Sources/...                  source notes and provenance
_Wiki/Maps/...                     topic and learning maps
```

StudyOS remains the human-readable long-term knowledge layer. GetInformation remains the
collection, computation, research-state, scheduling, and provenance engine.

Each exported note includes stable IDs and links:

```yaml
dossier_id:
source_run_id:
topic_ids:
evidence_ids:
experiment_ids:
privacy_scope:
canonical_output:
```

Obsidian wikilinks, embeds, callouts, Bases, and Canvas views can present the graph without
duplicating canonical source files. Existing `Research Workbench` and paper queue rules are
reused rather than replaced.

### 10.2 Zotero

Papers and legally stored PDFs synchronize bibliographic metadata, citekeys, local canonical
paths, reading state, and dossier links. Zotero remains the citation/PDF manager; StudyOS
contains reading and research notes; GetInformation contains evidence and research state.

### 10.3 Private GitHub

The future private repository stores:

- code, migrations, tests, skills, contracts, prompts, and renderers;
- sanitized fixtures, benchmark definitions, and evaluation results;
- architecture decisions and reproducible experiment manifests;
- generated patch proposals and reviewable configuration changes.

It must not store secrets, browser profiles, raw cookies, private full-text captures, database
dumps, or large generated artifacts. Large raw evidence belongs in local/VPS object storage;
Git stores manifests, hashes, and retrieval references. Git LFS is used only for deliberately
versioned medium-size assets, not as the general artifact store.

## 11. Storage and Runtime Topology

```text
Postgres          durable metadata, state, graph, tasks, metrics
Object storage    original documents, media, model traces, experiment artifacts
SQLite capsule    portable per-run replay package
JSONL             append-only event and trace stream
StudyOS           durable human knowledge and action notes
Private GitHub    code, policies, tests, skills, and reproducible manifests
```

The Mac is the authorized private-source node. The VPS is the public sensing, research,
scheduling, dashboard, and database node. Heavy GPU or large experiment workloads use an
adapter to external compute rather than running on the current 1 GB VPS.

## 12. Refactor and Cleanup Policy

Before deletion:

1. initialize the GetInformation git repository and create a baseline revision;
2. inventory source originals, private captures, databases, reports, backups, and code;
3. generate manifests, hashes, retention class, and restore instructions;
4. create one verified portable recovery bundle.

Retention classes:

```text
immutable_evidence   keep or archive with hash
active_research      keep online
reproducible_run     keep compact capsule and decisive artifacts
ephemeral            expire automatically
high_confidence_junk delete after manifest review
uncertain            quarantine for user review
```

Immediate refactor targets:

- separate production, test, and fixture databases;
- split oversized reporting, WebUI, and daily-heavy modules;
- replace path-existence goal scoring with behavioral acceptance;
- remove duplicate acceptance wrappers and obsolete renderers;
- remove synthetic report fallback and false-success semantics;
- add artifact and backup retention with disk pressure guardrails;
- migrate useful old records into dossiers, then archive obsolete schemas and runs.

## 13. Golden Dossier Benchmark

The first implementation is evaluated on a small, difficult benchmark rather than broad
collector counts. Initial candidates:

1. GPT/formal-mathematics proof development and what it implies for reasoning research.
2. Fei-Fei Li / World Labs world-model research trajectory and reproducible directions.
3. Kernel Design Agent / Humanize / AutoResearch methodology and coder-verifier experiments.
4. Codex/Claude capability updates as evidence of lab resource allocation and bottlenecks.
5. AI layoffs through technology, tax, rates, capital allocation, and labor-market mechanisms.

Each Golden Dossier must include:

- full or legally usable source documents from at least three independent source families;
- a timeline, graph, question tree, contradictions, and explicit evidence gaps;
- mechanism and background teaching sufficient for the user to understand the topic;
- at least three falsifiable hypotheses and one method-transfer opportunity;
- at least one executed experiment with a preserved baseline and metric;
- a forecast ledger entry with triggers and disconfirming evidence;
- equivalent Dashboard, HTML, Markdown, and StudyOS views;
- a Paper Atlas whose factual nodes and edges resolve to evidence receipts;
- at least two completed critic/revision passes for formal text and visual outputs;
- critic approval with no synthetic or unavailable-model fallback.

## 14. Ultra Implementation Sequence

### Phase 0: Stabilize and Recover

- free VPS disk space through manifest-driven cleanup;
- restore PostgreSQL, WebUI, systemd jobs, backups, and health checks;
- isolate test state and remove production-database contamination;
- initialize git and create the recovery baseline.

### Phase 1: Dossier Core

- add dossier schema, repository, state machine, event stream, and migration;
- map existing topics, evidence, analysis, hypotheses, experiments, and reports;
- add truthful completion and blocker semantics.

### Phase 2: Curated Source Universe and Profiles

- migrate the flat source registry into governed source, channel, document, and entity records;
- implement original-document versioning, profile timelines, trust lifecycle, coverage, and
  graph-based candidate expansion;
- establish high-quality finance, research, laboratory, university, and people source sets.

### Phase 3: Model-Agnostic Harness

- implement model drivers, capability negotiation, contracts, blackboard, context receipts,
  dynamic task graphs, critics, retry/escalation, and provider health;
- make the complete research loop executable through one strong reasoning/multimodal model,
  while retaining optional multi-provider routing;
- implement bounded text, image, screenshot, and graph evaluator-optimizer loops;
- build benchmark fixtures and cross-model conformance tests.

### Phase 4: Golden Research Loop

- complete the first three Golden Dossiers end to end;
- run real multi-source investigation and at least one executable experiment per dossier;
- build a complete Paper Atlas for every paper-centered Golden Dossier;
- use failures to repair the harness before restoring broad automation.

### Phase 5: Control Console

- build API, frontend shell, operational overview, dossier workbench, research traces,
  graph, Paper Atlas, multimodal review, experiments, foresight, outputs, agents,
  operations, and settings;
- perform iterative desktop, half-width, mobile, and empty/error-state visual QA.

### Phase 6: Output Family and StudyOS

- implement canonical dossier snapshots and renderer parity;
- add the deterministic visual compiler, generated explanatory media, and review receipts;
- connect StudyOS intake, promotion, backlinks, paper queue, Zotero, and HTML output;
- provide controlled private GitHub synchronization.

### Phase 7: Automation and Foresight

- reconnect public/private collectors, scheduling, source discovery, weak signals,
  trajectory analysis, forecast monitoring, and delivery;
- apply bounded daily and weekly budgets.

### Phase 8: Experiment and Evolution

- add external-compute adapters and richer experiment runners;
- close metric-based autoresearch, canary, keep/revert, and human-approved promotion loops.

### Phase 9: Final Consolidation

- delete proven-dead code and artifacts;
- finish backup/restore and portability acceptance;
- run production soak, failure injection, privacy audit, and final user acceptance.

## 15. User Review Checkpoints

Only four normal checkpoints require user feedback:

1. destructive cleanup manifest;
2. first complete Golden Dossier;
3. control-console visual candidates;
4. release-candidate acceptance.

External login, CAPTCHA, credentials, unexpected paid compute, or irreversible deletion are
hard blockers and require immediate approval. Other work proceeds autonomously through the
phase gates.

## 16. Production Acceptance

The system is production-ready only when:

- VPS disk use remains below the configured pressure threshold and restore is verified;
- PostgreSQL, dashboard, schedules, model providers, and notifications are healthy;
- tests cannot mutate production state;
- every high-priority person, lab, organization, and specialist source exposes verified
  channels, history, freshness, trust tier, and profile provenance;
- captured originals remain readable in the private dashboard with source URL, version,
  author, time, content hash, access scope, and raw/clean separation;
- source expansion grows coverage without allowing low-quality candidates to bypass the
  governed lifecycle;
- unavailable AI or insufficient evidence cannot produce a successful research status;
- a registered model can execute a compatible contract or return an explicit capability block;
- three Golden Dossiers satisfy the benchmark and include executed experiments;
- every paper-centered Golden Dossier exposes a traceable Paper Atlas, comparison view,
  novelty delta, and experiment path;
- formal reports and visuals expose revision history and cannot publish a first-draft artifact;
- the dashboard explains every active run, failure, model route, evidence source, and next action;
- HTML, Markdown, and StudyOS views agree on dossier facts and research state;
- private data never enters public outputs, GitHub, or unapproved VPS storage;
- self-evolution requires measured improvement and review before production promotion.
