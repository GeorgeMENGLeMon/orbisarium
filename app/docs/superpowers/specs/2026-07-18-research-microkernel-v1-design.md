# Research Microkernel v1 Design

## 1. Purpose

GetInformation should operate as a private AI research operating system, not as a
collection of scripts that happen to call models. The system must let a capable AI
observe the world, decide what deserves attention, create and revise research workflows,
run bounded experiments, critique its own work, and leave durable knowledge for the next
cycle.

The design uses a governed AI microkernel:

```text
maximum useful AI autonomy
+ deterministic state, permission, evidence, budget, and recovery guarantees
= long-running research intelligence without unbounded root access
```

This specification narrows and operationalizes the cognitive-plane design in
`2026-07-10-dossier-first-private-research-os-design.md`. It does not replace that product
specification.

## 2. Locked Decisions

- The runtime is model-agnostic and must work with one strong reasoning and multimodal
  model. Additional models are optimization routes, not correctness dependencies.
- AI owns semantic research decisions. Python owns durable execution semantics.
- Every formal research activity is a resumable `ResearchProcess` attached to a canonical
  dossier.
- Every agent reads and writes through the shared dossier blackboard. Independent hidden
  subagent state is not canonical memory.
- AI may autonomously search, browse, read, create child workflows, modify isolated
  worktrees, execute sandbox experiments, revise artifacts, restart approved services,
  and propose system improvements.
- Reversible work should proceed without per-action human confirmation when a valid
  autonomy lease exists.
- Irreversible or externally consequential actions require a short-lived break-glass
  lease or explicit standing policy.
- AI output is a proposal until the kernel validates and commits it.
- A model fallback, parse repair, missing tool, exhausted budget, or shallow draft is not
  successful research.

## 3. Why a Microkernel

### 3.1 Rejected: AI-in-script

The existing pattern of filling a fixed prompt, calling a model, and storing a response is
useful only as a low-level model driver. It cannot own evolving research questions,
multi-round search, task creation, interruption, recovery, or learning.

### 3.2 Rejected: unrestricted monolithic agent

Giving one model a shell, browser, database password, and broad instruction creates a
large unaudited failure domain. It encourages context drift, accidental data mutation,
unbounded spending, duplicated searches, and false completion.

### 3.3 Selected: governed AI microkernel

The microkernel keeps a small trusted base:

- process and dossier state;
- evidence identity and provenance;
- capability and permission enforcement;
- context allocation;
- task scheduling and budgets;
- transactions, checkpoints, rollback, and receipts;
- deterministic and semantic quality gates.

Research behavior remains dynamic and model-driven above this kernel.

## 4. Architecture

```mermaid
flowchart TB
    WORLD["World signals and user intent"] --> DRIVERS["Source and tool drivers"]
    DRIVERS --> EVENTS["Append-only evidence and event stream"]
    EVENTS --> INTERRUPTS["Interrupt router"]
    INTERRUPTS --> SCHEDULER["Research process scheduler"]
    SCHEDULER --> DIRECTOR["AI Research Director"]
    DIRECTOR --> CTX["Context and memory manager"]
    CTX --> COG["Cognitive operations"]
    COG --> SYSCALLS["Governed AI syscalls"]
    SYSCALLS --> DRIVERS
    COG --> BLACKBOARD["Canonical dossier blackboard"]
    BLACKBOARD --> DIRECTOR
    COG --> CRITIC["Semantic and visual critics"]
    CRITIC -->|revise or re-search| DIRECTOR
    CRITIC -->|validated| EXP["Experiment and action runtime"]
    EXP --> BLACKBOARD
    BLACKBOARD --> OUTPUTS["Research Artifact Package"]
    OUTPUTS --> DASH["Dashboard, HTML, Markdown, StudyOS, MCP"]
```

The kernel is a control plane. Collectors, model providers, browsers, code sandboxes,
renderers, and external compute are replaceable drivers.

## 5. Core Kernel Objects

### 5.1 ResearchProcess

Each investigation, evidence expansion, critique, experiment, rendering pass, or system
improvement is a process with a durable process control block.

```text
ResearchProcess
  process_id
  dossier_id
  parent_process_id
  process_type
  objective
  state
  priority
  autonomy_lease_id
  context_snapshot_id
  evidence_ids
  dependencies
  budget
  deadline
  checkpoint
  attempts
  blockers
  result_refs
  created_at / updated_at
```

Required states:

```text
candidate
queued
running
waiting_for_evidence
waiting_for_child
waiting_for_lease
completed_validated
completed_with_gaps
blocked_missing_evidence
blocked_model_unavailable
blocked_tool_unavailable
failed_retryable
failed_quality_gate
deferred_budget
cancelled
superseded
```

### 5.2 ResearchInterrupt

An interrupt wakes or creates a research process. Sources include:

- a high-value new publication or person update;
- a contradiction to an active hypothesis;
- an experiment result or failure;
- a forecast trigger;
- a user command or feedback action;
- stale evidence or a changed source;
- repeated collector, model, or workflow failure;
- a newly discovered opportunity, competition, benefit, or deadline.

The interrupt router deduplicates events and attaches them to existing dossiers before
creating new research programs.

### 5.3 AutonomyLease

AI receives capabilities through short-lived, scoped leases rather than permanent raw
credentials.

```text
AutonomyLease
  lease_id
  principal
  purpose
  dossier_ids
  allowed_capabilities
  allowed_paths
  allowed_services
  allowed_network_scopes
  privacy_scopes
  max_model_cost
  max_compute_cost
  max_wall_time
  rollback_anchor
  public_side_effects
  issued_at / expires_at
```

Leases are signed and bound to a context receipt. A child process cannot inherit more
authority than its parent.

### 5.4 CognitiveDecision

AI decisions are stored as compact, inspectable control records. Private chain-of-thought
is neither required nor treated as evidence.

```text
CognitiveDecision
  decision_id
  process_id
  operation
  decision_summary
  evidence_ids
  uncertainty
  proposed_syscalls
  child_workflow_requests
  expected_information_gain
  stop_or_continue
```

## 6. Autonomy Model

### 6.1 Default profile: frontier_autonomy

Without per-action confirmation, AI may:

- run public search, source discovery, browser retrieval, and backfill;
- read all evidence authorized for the dossier;
- create and prioritize child research workflows;
- write and revise analysis artifacts;
- create worktrees and edit repository code inside them;
- run tests, benchmarks, profilers, and sandbox experiments;
- create migrations and deployment proposals;
- apply reversible staging changes with an automatic snapshot;
- restart allowlisted non-critical GetInformation services;
- add candidate sources, people, hypotheses, experiments, and skills;
- render and iteratively review Markdown, HTML, diagrams, and images;
- pause a noisy or failing workflow pending review;
- automatically roll back failed reversible actions.

### 6.2 Break-glass capabilities

These actions require an explicit short-lived lease or a user-authored standing policy:

- exporting, replacing, or revealing secrets and raw authentication material;
- destructive production database operations without a verified restore point;
- deleting immutable evidence or the only valid backup;
- provisioning paid cloud resources or raising spending limits;
- making purchases or financial transactions;
- public posting, messaging, or publication in the user's name;
- accessing unrelated private directories or accounts;
- disabling audit, provenance, quality, backup, or rollback controls;
- irreversible production deployment when no rollback artifact exists.

The AI may prepare these actions completely and request one approval for the bounded lease.
It should not require repeated confirmation for each command inside the approved scope.

### 6.3 Privileged broker

Secrets and root-level operations remain behind a small privileged broker. The model never
receives raw secret values when an opaque credential handle is sufficient. The broker:

1. validates the lease and process identity;
2. snapshots affected state when possible;
3. executes the exact typed operation;
4. records stdout/stderr hashes and side effects;
5. verifies postconditions;
6. rolls back automatically when validation fails.

## 7. AI System Calls

The cognitive plane acts through typed syscalls rather than arbitrary hidden side effects.

```text
evidence.search(query, scope, time_window, budget)
evidence.retrieve(evidence_ids, required_rights)
source.expand(source_or_person_id, channel_types)
graph.connect(entity_refs, relation_hypothesis)
workflow.spawn(objective, dependencies, requested_capabilities)
workflow.request_context(missing_information, reason)
hypothesis.propose(statement, falsifier, evidence_ids)
experiment.compile(blueprint_id)
experiment.execute(run_id, compute_profile)
artifact.render(dossier_snapshot_id, view_id)
artifact.review(artifact_id, rubric_id, modalities)
system.propose_patch(target, expected_metric_gain)
system.apply_reversible(proposal_id, validation_contract)
```

Every syscall returns a receipt. Results become canonical only after validation.

The syscall broker validates the exact canonical target that the driver receives. A request may
not declare one allowlisted hostname, path, or service while smuggling a different target in an
untyped argument. Scheme, port, userinfo, resolved address class, path containment, privacy scope,
and public-side-effect policy are part of the typed operation contract.

External failures have explicit truth semantics. A provider timeout, connection reset, process
crash, partial write, or cancellation may mean that a side effect happened but its result is not
known. Such operations enter `blocked_unknown_external_outcome`, retain their reservation, and
require provider-specific reconciliation; they are never converted into a replayable ordinary
failure.

Runtime accounting comes from monotonic measurement and trusted provider/gateway receipts. Model
or worker self-reported cost and duration are diagnostic estimates only. Process, lease, and
orchestrator accounting are reconciled atomically and idempotently against one anchored execution
receipt.

Each research-process attempt owns a process-scoped orchestrator session and an immutable evidence
snapshot. Its deterministic run ID, contract digest, context receipt, snapshot digest, and budget
receipt are persisted before or immediately around execution so restart cannot silently create a
second model/tool call. A bare orchestrator instance is never shared across unrelated processes.

### 7.1 Stage A trust boundary

Stage A proves the control-plane substrate; it does not claim that an in-process Python callback
is a security sandbox. Untrusted model and worker payloads receive no repository handle, database
credential, receipt-signing key, driver-registration API, raw socket, host service capability, or
secret value. Python configuration code that constructs the kernel remains part of the trusted
computing base.

Until Stage C supplies a broker-owned connector or an isolated executor with hard cancellation,
real network access, filesystem mutation, service restart, cloud mutation, public posting, and
other external side effects fail closed. A handler cannot elevate itself by setting a
`trusted=True`-style flag. After any external dispatch begins, every exception is an unknown
external outcome unless the broker can reconcile it through independently verifiable provider
evidence. Deterministic failure is limited to validation rejected before dispatch.

Completion and usage receipts are kernel-authenticated capabilities. Caller-selected hashes,
worker-reported costs, and self-described peer addresses are not authority. Generic driver output
is restricted to allowlisted structured metadata; redaction remains defense in depth rather than
the primary secrets boundary.

## 8. Scheduler and Attention

The scheduler combines AI estimates with deterministic limits. It does not simply process
items in arrival order.

The default priority model is:

```text
priority =
  expected_information_gain
  * personal_research_relevance
  * scientific_or_strategic_impact
  * urgency
  * evidence_gap_value
  / expected_cost_and_risk
```

AI estimates semantic dimensions and explains them. The kernel enforces hard budgets,
deadlines, privacy, concurrency, source health, and starvation prevention.

Supported scheduling behavior:

- preempt a low-value scan for a high-impact interrupt;
- checkpoint and resume long research;
- coalesce duplicate child searches;
- defer expensive work without losing it;
- reserve capacity for user-requested work;
- periodically revisit unresolved high-value hypotheses;
- stop when marginal evidence gain falls below a configured threshold.

## 9. Memory Hierarchy

The system uses multiple memory classes rather than one ever-growing prompt.

```text
L0  Active process context
    exact task, current evidence slices, recent child results, constraints

L1  Dossier blackboard
    thesis, timeline, claim ledger, hypotheses, graph neighborhood, open questions

L2  Semantic research memory
    papers, people, labs, methods, topics, experiments, reusable idea signatures

L3  Episodic execution memory
    prior decisions, searches, failures, critiques, model and tool receipts

L4  Immutable evidence archive
    original documents, captures, media, PDFs, code, hashes, provenance
```

The context compiler builds a task-specific working set from these layers. It must preserve
evidence identifiers and omit unrelated bulk. Workers may request more context; the
orchestrator decides whether to allocate it or create a retrieval workflow.

## 10. Cognitive Runtime

The AI Research Director is not a fixed report prompt. It receives a dossier snapshot,
interrupt, budget, capability inventory, and unresolved-state summary. It returns a dynamic
workflow graph.

Available cognitive operations include:

```text
observe
triage
frame_problem
generate_questions
plan_search
read_deeply
connect_graph
detect_contradictions
infer_causes
mine_weak_signals
propose_hypotheses
design_experiments
implement_in_sandbox
evaluate_results
criticize
revise
synthesize
forecast
propose_system_improvement
```

These are contracts and cognitive operators, not personas. A single strong model may run
all of them over different evidence slices and tool policies. Expert-lens RAG may alter
attention, problem generation, and experimental aesthetics, but cannot override evidence.

Workers may request nested research. The orchestrator validates the proposed child graph,
caps depth and fan-out, allocates context, and preserves a shared dossier identity. This
allows complex investigation without independent-context drift.

## 11. Research Loop

```text
interrupt or open question
-> create/resume ResearchProcess
-> compile context working set
-> AI Research Director proposes workflow
-> workers search/read/connect/experiment
-> commit new evidence and structured findings
-> AI critic identifies gaps, drift, and shallow reasoning
-> re-search or revise
-> execute falsifiable experiment when possible
-> update dossier, graph, hypothesis, and forecast ledgers
-> render multiple views
-> leave next interrupts and exploration tasks
```

A process can run for hours or days across restarts. Completion is a state transition, not
a sentence produced by a model.

## 12. Quality and Truth Semantics

Formal outputs require both deterministic and semantic acceptance:

- every factual claim links to evidence;
- commentary, inference, forecast, and private prior remain distinct;
- important original documents are available, not replaced by lossy summaries;
- research explains mechanism and context;
- claimed novelty is compared with adjacent work;
- hypotheses include uncertainty and falsification;
- experiments define baseline, metric, environment, and expected failure;
- final synthesis addresses critic findings;
- visual artifacts pass screenshot review;
- incomplete work is labelled with exact gaps.

An AI critic may order revision, generate new research tasks, reject an artifact, or accept
it with gaps. The critic cannot silently rewrite failed status into success.

## 13. Experiment and Action Runtime

AI should act on useful ideas instead of returning recommendation lists.

```text
research idea
-> experiment blueprint
-> environment and baseline lock
-> executable run
-> metrics and artifacts
-> independent evaluation
-> keep / revert / revise / proposal
-> dossier and method-memory update
```

The VPS remains the control plane. CPU-safe experiments run locally. GPU, long-running, or
large-data experiments use an external-compute adapter. Every experiment keeps code, inputs,
environment, logs, metrics, and decision receipts.

## 14. Self-Evolution

The system may improve its own collectors, prompts, context policies, model routes,
renderers, skills, and research methods through the same experiment protocol.

```text
observed weakness
-> improvement hypothesis
-> isolated patch
-> Golden Dossier or component benchmark
-> compare quality, cost, latency, and reliability
-> critic review
-> keep / revert / promotion proposal
```

No code is promoted merely because an AI says it looks better. Measured improvement and a
recoverable deployment path are required. Low-risk improvements may be auto-promoted under
a standing policy; high-risk changes remain proposals.

## 15. Research Artifact Package

The canonical output is not a single report. Each dossier exposes views over the same state:

- original evidence viewer;
- evidence and claim ledger;
- topic timeline;
- paper lineage and field atlas;
- people, lab, organization, and project graph;
- deep analysis artifact;
- hypotheses, contradictions, forecasts, and opportunities;
- experiment blueprints, runs, metrics, and decisions;
- Markdown and Obsidian notes;
- interactive HTML and generated diagrams;
- machine-readable API, SQL, JSON, and MCP resources.

Renderers may compress or rearrange information but cannot invent independent truth.

## 16. Control Console

The Dashboard is the operating-system console. It should expose:

- system health, storage, providers, model availability, and budgets;
- active, queued, blocked, deferred, and failed research processes;
- current cognitive stage and child workflow tree;
- context receipt, evidence set, allowed capabilities, and autonomy lease;
- source coverage and collector failures;
- dossier thesis, timeline, graph, open questions, and evidence gain;
- experiment status, live logs, metrics, and keep/revert decisions;
- artifact drafts and critic revisions;
- self-evolution proposals and measured deltas;
- pause, resume, reprioritize, approve lease, rollback, and inspect controls.

The same control plane should later be exposed through authenticated MCP/App tools so
ChatGPT Work can inspect dossiers, queue research, approve bounded actions, and open views.

## 17. Current Implementation Mapping

Existing foundations to preserve and consolidate:

- `src/getinfo/dossiers/state_machine.py`: dossier lifecycle;
- `src/getinfo/dossiers/repository.py` and Postgres/SQLite adapters: durable state;
- `src/getinfo/harness/contracts.py`: typed execution objects and permits;
- `src/getinfo/harness/orchestrator.py`: blackboard allocation, model/tool gateway,
  budgets, retries, checkpoints, and terminal reduction;
- `src/getinfo/harness/drivers.py`: capability-based model routing;
- `src/getinfo/intelligence/agent_quality_loop.py`: shared-context AI critic,
  dispatch, review, and resume receipts;
- `src/getinfo/intelligence/research_expansion.py`: contextual research;
- `src/getinfo/intelligence/research_invention.py`: hypotheses and experiments;
- `src/getinfo/intelligence/experiment_*.py`: experiment compilation, execution,
  evaluation, and decision;
- `src/getinfo/pipeline/contract_runner.py`: current pipeline entrypoint;
- `src/getinfo/webui/server.py`: current dashboard surface.

The main architectural defect is that not every collection, analysis, experiment, and output
path is required to enter through the governed orchestrator. V1 must make the microkernel the
only formal research execution path while preserving compatibility adapters for existing
contracts during migration.

## 18. Research Microkernel v1 Scope

V1 implements these six vertical capabilities:

1. **Process registry**
   - durable ResearchProcess records, dependencies, checkpoints, and truthful states;
2. **Interrupt and scheduler service**
   - event ingestion, dedupe, priority, preemption, resume, and budget admission;
3. **Context and memory manager**
   - dossier working-set compilation with evidence-preserving receipts;
4. **AI Research Director and syscall broker**
   - dynamic workflow generation, nested requests, typed actions, and capability leases;
5. **Unified experiment/action path**
   - blueprint to execution, metric evaluation, rollback, and dossier update;
6. **Operating console**
   - live process, context, evidence, budget, experiment, artifact, and approval views.

V1 is proven with one complete Golden Dossier before broad migration.

## 19. Acceptance Criteria

- A new signal creates or attaches to a dossier and raises a deduplicated interrupt.
- The scheduler creates a persistent ResearchProcess with a priority explanation and budget.
- The AI Research Director generates a non-static workflow from live dossier state.
- A worker can request a nested child workflow without losing shared context or authority bounds.
- The process can be interrupted, the host restarted, and execution resumed from a checkpoint.
- Every model and tool action has a context-bound receipt.
- AI can autonomously search, edit an isolated worktree, run tests, and execute a sandbox
  experiment under `frontier_autonomy`.
- A break-glass action is blocked without a valid lease and proceeds without repeated prompts
  after a bounded lease is approved.
- The research loop performs at least one critic-driven re-search or revision pass.
- At least one hypothesis becomes an executable experiment with preserved baseline and metric.
- Failed experiments roll back or produce an explicit gap-bearing decision.
- The final Golden Dossier includes original evidence, graph, timeline, analysis, hypothesis,
  experiment result, and Markdown/HTML/Dashboard views over the same canonical state.
- Dashboard controls can inspect, pause, resume, reprioritize, approve a lease, and roll back.
- No fallback or unavailable model result is reported as completed research.

## 20. Rollout Sequence

```text
Stage A  Kernel convergence
         process registry, event stream, scheduler, lease broker, compatibility adapters

Stage B  Cognitive runtime
         Research Director, context compiler, dynamic workflow graph, critic loop

Stage C  Action runtime
         sandbox editing, experiments, metrics, rollback, external-compute adapter

Stage D  Golden Dossier boot test
         one real topic from signal to validated multi-view artifact

Stage E  Control console and MCP/App bridge
         Activity Monitor-style Dashboard plus ChatGPT Work access

Stage F  Self-evolution and broad migration
         benchmarked improvements and conversion of legacy paths
```

Large module cleanup occurs behind compatibility interfaces and Golden regression tests. The
goal is a smaller trusted kernel and replaceable drivers, not fewer lines at the cost of lost
behavior.
