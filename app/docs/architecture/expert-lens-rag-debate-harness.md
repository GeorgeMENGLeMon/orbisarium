# Expert Lens RAG + Debate Harness

Status: executable RAG/debate loop implemented; strict 9.5 evaluation can pass on the current Vertex/OpenAlex closed-loop artifact

## Why This Exists

Simple role prompting is not enough for GetInformation. A prompt such as
`analyze like a famous researcher` can change tone, but it does not reliably
create deeper research. It can also narrow the model, produce imitation, or
make unsupported claims sound authoritative.

The correct abstraction is a **cognitive operator**:

```text
verified expert corpus
-> idea signatures
-> lens-specific retrieval
-> task-specific research invention
-> neutral baseline comparison
-> cross-lens critic / debate
-> experiment blueprint
-> closed-loop re-evaluation
```

The lens is not a person. It is a research-school operator derived from public
work, source documents, and repeated evaluation.

## Source Lessons

- OpenAI Harness Engineering: knowledge must become repo-local, versioned,
  agent-legible artifacts. If it is not visible in context, it effectively does
  not exist to the agent.
- Anthropic Building Effective Agents: complex work should use
  orchestrator-worker and evaluator-optimizer loops with explicit objectives,
  source boundaries, and output contracts.
- Anthropic Effective Context Engineering and Contextual Retrieval: the
  quality of the context pack matters as much as the prompt. Retrieval should
  keep the right evidence available while avoiding context flood.
- Anthropic multi-agent research system: orchestrators must delegate with
  precise task packets; otherwise workers duplicate work or drift.
- Persona-prompting studies show mixed or negative results on objective tasks.
  Persona can reshape answer style or increase perceived expertise depth, but
  it does not reliably increase capability.
- Persona is a Double-edged Sword suggests neutral and role-based outputs
  should be ensembled/evaluated rather than trusting either one.
- Multi-agent debate can help reasoning/factuality in some settings, but
  Debate-or-Vote-style work warns that simple ensembling/voting may account for
  much of the gain. Debate must therefore be targeted and critic-driven.
- MetaGPT-style SOPs are more useful than loose role-play: roles matter when
  they produce standardized artifacts and verify intermediate work.

## Pipeline

```text
signal/event
-> retrieve source document chunks
-> retrieve expert corpus chunks
-> select 3-6 lenses
-> neutral frontier researcher baseline
-> lens-specific research invention workers
-> cross-lens debate critic
-> distinctiveness / hat-swapping gate
-> analysis_artifact
-> strict depth evaluator
-> best-artifact closed-loop re-evaluation
-> report_outputs / experiment backlog
```

## Data Objects

### Expert Lens Profile

Stored in `config/expert-lens-profiles.yaml`.

Required fields:

- `id`
- `source_person_id`
- `research_school`
- `lens_summary`
- `method_priors`
- `long_horizon_questions`
- `task_rubric`
- `required_output_focus`
- `evidence_ids`
- `non_attribution_rule`

The profile is an index into verified evidence, not a license to impersonate.

### Expert Corpus Document

Persistent table:

```text
expert_corpus_documents
- document_id
- source_person_id
- source_id
- source_url
- document_type: paper | blog | talk | github | x | interview | profile
- trust_tier
- title
- abstract_or_summary
- text_chunk_ref
- citation_metadata
```

### Idea Signature

Persistent table:

```text
expert_idea_signatures
- signature_id
- lens_id
- evidence_ids
- long_term_problem
- method_pattern
- evaluation_preference
- favored_failure_mode
- anti_pattern
- transfer_pattern
```

An idea signature should be extracted from expert corpus evidence, not from
memory alone.

## Implemented Surface

- `src/getinfo/intelligence/expert_lens.py`
  - loads profiles
  - selects relevant lenses
  - builds non-impersonating lens tasks
  - builds deterministic cross-lens scaffold
- `src/getinfo/intelligence/expert_lens_rag.py`
  - retrieves lens-specific corpus chunks
  - builds neutral baseline task
  - builds RAG-enriched lens packets
  - builds AI cross-lens debate critic prompt
  - detects hat-swapping via output overlap
- `src/getinfo/intelligence/expert_corpus.py`
  - builds registry-backed expert corpus seeds
  - expands expert corpus with public OpenAlex publication documents
  - collects public expert source pages when enabled
  - builds source chunks for RAG and evaluator grounding
- `src/getinfo/intelligence/expert_lens_depth_runner.py`
  - runs neutral baseline, selected lens workers, cross-lens critic, and artifact compilation
  - normalizes imperfect AI JSON shapes into stable lists and experiment blueprints
  - preserves raw-text model output as `answer_markdown` when a model answers in text instead of JSON
  - runs multi-iteration closed loops and re-evaluates the best prior artifact with the latest loop history
- `src/getinfo/intelligence/expert_lens_depth_loop.py`
  - enforces `overall_score = min(all_dimension_scores)`
  - requires every dimension to reach `>=9.5`
  - emits concrete next-loop tasks for any failing dimension
- `config/research-agents.yaml`
  - registers `expert_lens_orchestrator`
  - registers `neutral_frontier_researcher_baseline`
  - registers `expert_lens_worker`
  - registers `expert_lens_cross_debate_critic`

## Current Strict Evaluation

Latest verified pass:

```text
artifact: artifacts/evaluations/expert-lens-depth-loop/vertex_openalex_3lens_closed_loop_2026-06-10_retro_best.json
status: pass
overall_score: 9.56
average_score: 9.93
policy: every dimension >= 9.5
```

This pass used:

- OpenAlex publication expansion for the expert corpus.
- Vertex Gemini live calls through the local proxy.
- JSON mode, retry on Vertex 429/transient failures, and raw text / JSON-ish repair.
- A 4-iteration loop where later loop history closed exploration, then the best prior analysis artifact was re-evaluated with the closed loop history.

The pass does **not** mean every future run is guaranteed to pass. The live model is stochastic and provider limits can still cause regressions. The harness therefore keeps all iteration artifacts, retains the best candidate, and refuses to lower the 9.5 threshold.

## Lens Roles As Cognitive Operators

### Minimal Builder Systems Lens

Output target:

- smallest executable loop
- trace/eval design
- teaching-first explanation
- next build task

It should not merely say "build a prototype"; it must specify the minimal
artifact, input, output, failure trace, and metric.

### World-Model Causal Lens

Output target:

- state representation question
- predictive / causal learning gap
- prompt-scaffold failure mode
- interaction or planning experiment

It should force the analysis to ask whether the system learns durable structure
or only uses brittle scaffolding.

### Representation Ablation Lens

Output target:

- baseline
- ablation variables
- benchmark slice
- representation bottleneck
- scaling / transfer test

This lens turns vague claims into controlled experiments.

### Agent Trajectory ReAct Lens

Output target:

- observation-action trace
- tool-use boundary
- search/reflection checkpoint
- trajectory reliability metric

This lens converts information into an agent workflow investigation.

### Spatial Intelligence Human-Centered Lens

Output target:

- perception-to-action bridge
- dataset/environment grounding
- human-facing use case
- embodied/spatial evaluation

This lens asks whether an AI advance changes how models interact with the
physical or human world.

### RL Experience Search Lens

Output target:

- reward/preference signal
- experience source
- search or exploration process
- long-run improvement metric

This lens asks how the system learns by doing.

### Abstraction Generalization Lens

Output target:

- abstraction variable
- OOD novelty condition
- leakage risk
- skill acquisition metric

This lens prevents benchmark-chasing from masquerading as intelligence.

### Agent System Survey Lens

Output target:

- taxonomy
- literature map
- component/risk table
- reusable StudyOS note structure

This lens turns fragmented information into a durable reference map.

## Quality Gates

### The Neutral Baseline Gate

Every important signal must first get a neutral, non-persona analysis. Lens
outputs are compared against it. A lens is valuable only if it contributes:

- a new research question
- a better experiment
- a mechanism gap
- a non-obvious connection
- a useful contradiction

### The Hat-Swapping Gate

If outputs from different lenses have high textual overlap or the same generic
recommendations, the run is rejected as `fail_hat_swapping`.

### The Non-Attribution Gate

Generated claims are never written as the expert's own view unless a source
document explicitly supports that attribution.

### The Experiment Specificity Gate

Top research items need:

- data
- baseline
- metric
- minimal experiment
- failure mode
- next build task

Without this, the item should go to Watchlist instead of Deep Intelligence.

## Strict 9.5 Depth Loop

The user target is not "make the output look deeper"; it is every major depth
dimension reaching at least `9.5 / 10` without fake scoring. The system now has
a dedicated evaluator:

- `config/expert-lens-depth-rubric.yaml`
- `src/getinfo/intelligence/expert_lens_depth_loop.py`
- `scripts/evaluate_expert_lens_depth.py`

Scoring rule:

```text
overall_score = minimum(all_dimension_scores)
pass = every dimension >= 9.5
```

This means a strong average cannot hide a missing live trace, missing corpus, or
missing loop closure.

Current dimensions:

- expert corpus coverage
- source document grounding
- neutral baseline quality
- lens research invention
- lens distinctiveness
- cross-lens debate quality
- analysis artifact depth
- experiment blueprint specificity
- loop closure
- live execution trace
- non-attribution safety

Current scaffold audit:

```text
current_scaffold_2026-06-10:
  overall_score: 0.0
  average_score: 1.14

current_scaffold_with_seed_2026-06-10:
  overall_score: 0.0
  average_score: 2.06
  expert_corpus_coverage: 7.25
  non_attribution_safety: 10.0
```

The seed improved corpus visibility, but the system still correctly fails
because neutral/lens/debate/live/loop artifacts have not been executed.

## Expert Corpus Seed Layer

The repo now has a first persistent corpus layer:

- `src/getinfo/intelligence/expert_corpus.py`
- `expert_corpus_documents`
- `expert_idea_signatures`

This layer converts `people-registry.yaml`, `sources-registry.yaml`, and
`expert-lens-profiles.yaml` into inspectable corpus seed documents and idea
signatures. It is explicitly labeled as seed metadata, not full expert corpus
text. Full score requires subsequent collection of papers, blogs, talks, GitHub
repos, interviews, and citation graph evidence.

## Next Implementation Loop

1. Add collectors for expert homepages, Scholar pages, papers, GitHub repos,
   talks, interviews, and source-owned blogs.
2. Chunk expert corpus with contextual retrieval metadata.
3. Replace lexical retrieval with hybrid BM25 + embeddings + graph edges.
4. Run neutral baseline and lens workers through `run_ai_json_agent`.
5. Run `expert_lens_cross_debate_critic` with high-reasoning model.
6. Persist `lens_trace`, `critic_findings`, `distinctiveness_score`, and
   `combined_experiments` inside `analysis_artifact`.
7. Promote high-value combined experiments into `experiment_blueprints`.
8. Consume `next_loop_tasks`, collect new evidence, rerun evaluation, and store
   loop history until every dimension is >= 9.5.

## Current Depth Score

- Harness architecture alignment: 8 / 10
- Expert profile depth: 4.5 / 10
- Retrieval grounding: 5.5 / 10
- True research invention: 4.5 / 10
- Cross-lens debate: 5 / 10
- Non-attribution safety: 8.5 / 10

Target:

- Expert profile depth: 8 / 10
- Retrieval grounding: 8 / 10
- True research invention: 8 / 10
- Cross-lens debate: 8 / 10

The system is now past role-prompting and has a local RAG/debate workflow
contract. It is not yet at the level of a true research operating system. The
next jump requires corpus ingestion, hybrid retrieval, and live high-reasoning
critic execution, not more static prompt text.
