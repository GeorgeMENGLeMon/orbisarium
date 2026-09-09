# Adaptive Intelligence Graph V2

## Summary

The current "information neuron" idea is valuable, but it should not become a
literal neural-network simulation. A better architecture is an **adaptive
intelligence graph**:

```text
evidence memory
-> entity/topic graph
-> activation and propagation
-> inquiry planning
-> active retrieval
-> research invention mining
-> hypothesis and contradiction ledger
-> experiment compiler
-> synthesis artifact
-> report/product renderer
-> feedback and skill evolution
```

An information item is not a news card. It is a node that receives context,
activates adjacent nodes, emits exploration branches, and changes the research
system around it.

## Research Basis

The design borrows four practical lessons from current agent and graph-RAG
systems:

- OpenAI's harness engineering argument: durable knowledge, rules, and skills
  should live in the repository, and agents improve when the environment becomes
  legible and verifiable.
- The Codex harness pattern: multiple surfaces can share one agent loop if the
  protocol, state, and artifacts are structured.
- Anthropic's agent patterns: complex tasks should use sequential,
  parallelized, orchestrator-worker, and evaluator-optimizer workflows instead
  of one monolithic prompt.
- GraphRAG and recent agentic GraphRAG work: complex research questions need
  both raw document chunks and graph context, plus follow-up question
  generation, local/global search, and evidence sufficiency checks.

References:

- OpenAI Harness Engineering: https://openai.com/index/harness-engineering/
- OpenAI Codex Harness / App Server: https://openai.com/index/unlocking-the-codex-harness/
- Anthropic Building Effective AI Agents: https://resources.anthropic.com/building-effective-ai-agents
- Microsoft GraphRAG overview: https://microsoft.github.io/graphrag/query/overview/
- Microsoft GraphRAG indexing architecture: https://microsoft.github.io/graphrag/index/architecture/
- TechGraphRAG: https://arxiv.org/abs/2606.01613
- Agentic RAG with Knowledge Graphs: https://arxiv.org/abs/2507.16507
- Abductive reasoning in knowledge graphs: https://arxiv.org/abs/2312.15643

## Core Refactor

The system should be organized around seven interacting loops rather than one
linear pipeline.

### 1. Evidence Loop

Purpose: preserve reality before interpretation.

```text
collectors
-> raw_events
-> normalized_events
-> source_documents
-> document_chunks
-> evidence_spans
```

Rules:

- Every formal claim must point to evidence.
- Original document chunks are first-class; summaries are not enough.
- Private evidence is a private prior unless validated by public sources.
- Media assets are evidence only when marked as evidence assets.

### 2. Graph Memory Loop

Purpose: turn fragments into a living research graph.

```text
entities / people / labs / papers / repos / markets / policies
-> entity_edges
-> topic_evidence
-> topic_timeline
-> information_neurons
-> information_synapses
```

The graph should support:

- local search around one item
- global search over communities/themes
- DRIFT-style expansion from local evidence into broader context
- topic community reports for human and agent reading

Future implementation:

- Add `topic_communities`.
- Add `community_reports`.
- Add `graph_rank_snapshots`.
- Use Personalized PageRank or a simpler topic authority score before adding a
  graph database.

### 3. Activation And Propagation Loop

Purpose: decide whether a signal matters and what it activates.

Current implementation:

- `information_neurons`
- `information_synapses`
- `contextual_excavation_gate_agent`

Recommended semantics:

```text
activation = evidence strength
           + source diversity
           + graph centrality
           + topic novelty
           + personal research taste
           + opportunity potential
           - noise / duplication / unsupported commentary
```

Neuron states:

- `watching`: low but not discarded
- `activated`: worth context backfill
- `firing`: creates immediate deep research work
- `refractory`: too noisy, too duplicated, or too private/commentary-heavy

Synapse types:

- `incoming_evidence`
- `incoming_author_prior`
- `incoming_lab_strategy`
- `incoming_market_policy`
- `catalyst_topic`
- `contradiction`
- `outgoing_exploration`
- `outgoing_hypothesis`
- `outgoing_experiment`
- `outgoing_report`

### 4. Inquiry Loop

Purpose: convert activation into active research.

```text
contextual excavation gate
-> next_exploration_tasks
-> exploration_loop
-> critique gaps
-> follow-up queries
-> re-search
-> synthesis
-> graph update
```

This is where the system stops being a passive collector.

The inquiry loop should use:

- route-specific search plans
- source sufficiency rubrics
- drift guards so search does not wander uselessly
- contradiction checks
- "what evidence would change my mind?" tasks
- task budgets and stop conditions

### 5. Hypothesis And Experiment Loop

Purpose: turn reading into research action.

```text
latent_connections
-> research_hypotheses
-> research_ideas
-> method_patterns
-> experiment_blueprints
-> contradiction ledger
-> reproduction_plan
-> experiment_runs
-> result_evaluations
-> updated hypotheses
```

Required hypothesis fields:

- claim
- evidence ids
- uncertainty
- predicted observation
- disconfirming evidence
- next test
- status

Required invention fields:

- research problem reframe
- novelty gap map
- method transfer candidates
- invention hypotheses
- experiment blueprints
- implementation architecture
- personal research fit
- failure modes and falsification criteria
- next build tasks

Required experiment fields:

- dataset
- code or baseline
- compute estimate
- metric
- minimum reproducible test
- expected result
- observed result
- follow-up decision

The system should not stop at "this is well sourced." That is a grounding
criterion, not the goal. The goal is to discover whether an information neuron
can become a research problem, a transferable method, an experiment, a benchmark,
a model-training idea, a StudyOS note, or a paper/project seed.

### 6. Research Invention Loop

Purpose: extract innovation and personal research value before rendering.

```text
contextual excavation
-> research_problem_reframe
-> novelty_gap_map
-> method_transfer_candidates
-> invention_hypotheses
-> experiment_blueprints
-> implementation_architecture
-> personal_research_fit
-> next_build_tasks
```

This loop answers:

- What research question is hidden inside this signal?
- What gap or ignored variable does it expose?
- Can the method transfer to optimization, code generation, finance modeling,
  world models, agent runtimes, or the user's model work?
- What one-day, one-week, and one-to-two-month experiments should be run?
- What would falsify the idea quickly?
- What should the user learn, implement, or add to StudyOS next?

### 7. Synthesis And Evolution Loop

Purpose: make the system improve.

```text
analysis_artifact
-> report_outputs
-> user feedback
-> failed-run traces
-> skill_candidates
-> skill_evaluations
-> promotion notes
-> repo-local skills/docs/hooks
```

Formal reports should be views over analysis artifacts, not analysis engines.

The evolution loop should answer:

- Which repeated workflow succeeded?
- Which collector failed often?
- Which search strategy found high-value evidence?
- Which report section produced useful follow-up?
- Which skill should be created, evaluated, or promoted?

## Whole-System Architecture

Recommended V2 runtime:

```text
systemd / cron / local hybrid trigger
  -> contract_runner
    -> collectors
    -> document grounding
    -> candidate queue and ranker
    -> topic assignment and backfill
    -> graph memory update
    -> information neuron activation
    -> contextual excavation gate
    -> research invention mining
    -> active exploration
    -> graph refresh
    -> daily heavy specialist lanes
    -> experiment compiler
    -> skill factory
    -> report family renderer
    -> WebUI / Obsidian / archive
```

AI models are not the database and not the scheduler.

AI models are used for:

- critique
- query generation
- synthesis
- hypothesis generation
- teaching/explanation
- report prose
- skill repair proposals

Python owns:

- persistence
- idempotency
- dedupe
- source routing
- provenance
- retry and fallback
- run traces
- quality gates
- task scheduling

## What To Keep

Keep these current decisions:

- source documents and chunks before formal analysis
- analysis-first rendering
- topic backfill before report writing
- research expansion fields
- exploration tasks
- information neuron activation
- private evidence as private prior
- Codex High as primary deep analysis lane
- Vertex Gemini as external reviewer/advisor
- deterministic tests and traces

## What To Reframe

Reframe:

- `information_neurons` should be a graph activation layer, not a full brain
  simulation.
- `daily_heavy` should become a consumer of an activated graph state, not a
  collector summary writer.
- `research_expansion` should become the bridge between graph activation and
  active inquiry.
- `report_outputs` should stay late in the pipeline.
- `skills` should be promoted from measured repeated workflows, not from vibes.

## Concrete Next Implementation Steps

### P0. Graph Activation Contract

Add a reusable contract step:

```text
information_neurons.build
-> graph_rank.compute
-> inquiry_plan.build
```

Acceptance:

- every Top topic has activation state
- every activated topic has at least one outgoing exploration branch
- every firing topic has evidence and contradiction slots

### P0. Inquiry Planner

Create `src/getinfo/intelligence/inquiry_planner.py`.

Inputs:

- information neuron
- synapses
- contextual excavation payload
- topic timeline
- source document chunks

Outputs:

- prioritized exploration tasks
- stop conditions
- provider routing plan
- expected evidence type

### P0. Contradiction Ledger

Create or extend:

- `contradiction_items`
- `hypothesis_tests`

The system should explicitly track:

- claims that conflict
- sources that disagree
- assumptions that may be false
- what would falsify a hypothesis

### P1. Topic Community Reports

Inspired by GraphRAG community reports, generate durable summaries for topic
clusters:

- `topic_communities`
- `topic_community_reports`

These should be reusable context for future daily runs.

### P1. Personalized Research Taste Model

Create a small model over your feedback:

- preferred topics
- preferred people/labs
- preferred output depth
- ignored source patterns
- learning goals
- research projects

This should influence activation, not override evidence.

### P1. Experiment Workbench

Expand `experiment_runs` into a small research workbench:

- link paper to code
- create minimal reproduction plan
- produce shell/notebook scaffold
- evaluate result
- feed result back into hypotheses

### P2. Skill Evolution Flywheel

Make skill promotion evidence-based:

```text
repeated successful task
-> candidate skill
-> eval fixture
-> dry run
-> promotion note
-> human approval
-> active skill
```

## Design Principle

The right metaphor is not:

```text
news list -> summary
```

It is:

```text
living research graph
-> activated local subnetworks
-> active inquiry
-> hypothesis and experiment
-> synthesis
-> feedback-driven evolution
```

The system should not merely remember what happened. It should notice which
local part of your research graph started firing, ask why, search for missing
inputs, and turn the activation into a learning or experiment path.
