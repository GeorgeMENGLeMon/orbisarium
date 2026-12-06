# Analysis-First Render Harness

## Summary

GetInformation reports are not news summaries. A formal daily note, Research Brief, paper explainer, or Obsidian note is only a view over a completed analysis state.

The required chain is:

```text
raw_events
-> normalized_events
-> candidate_items / signal_scores
-> signal_events
-> topic backfill
-> information neuron activation
-> research expansion
-> research invention mining
-> specialist analysis lanes
-> analysis_artifact
-> renderer
```

Renderers format analysis. They must not invent missing reasoning, background, or conclusions.

Evidence grounding is only the foundation. The private intelligence product is
not finished when it proves that a signal is sourced. A top signal must be
mined for research value: what research problem it implies, what gap it exposes,
which method can transfer elsewhere, what experiment can falsify it, and how the
user can turn it into a concrete research or learning project.

## Analysis Artifact

Each top item or topic needs an `analysis_artifact` before it can become formal report text.

Required fields:

- `source_evidence_ids`: source-backed event IDs.
- `source_links`: original URLs and provenance.
- `question_tree`: the research questions the item must answer.
- `research_context`: what happened and how much evidence exists.
- `mechanism_explanation`: technical, scientific, proof, product, policy, or market mechanism.
- `paper_walkthroughs`: abstract reading plan, prerequisites, method map, innovation, and extension path.
- `people_graph_notes`: people, labs, organizations, papers, projects, coauthors, mentions, and unresolved graph work.
- `finance_policy_links`: rates, liquidity, tax/accounting, capex, layoffs, markets, crypto, AI infra, and risk links when relevant.
- `lab_strategy`: what a lab, company research team, or researcher cluster may be strategically moving toward.
- `paper_lineage`: prior work, method inheritance, related work, follow-up candidates, benchmark and code lineage.
- `reproduction_plan`: dataset, code availability, compute estimate, minimal experiment, metric, and blocked reason when missing.
- `latent_connections`: hidden or weakly evidenced links across labs, papers, people, products, finance, policy, and implementation.
- `hypotheses`: explicit inference/forecast candidates that need repeated evidence.
- `contradictions`: conflicting evidence or plausible counter-explanations.
- `opportunity_vectors`: early research, product, learning, or implementation opportunities.
- `next_exploration_tasks`: the next public/private searches, backfills, reproductions, or verification steps.
- `implementation_steps`: concrete learning, reproduction, experiment, or build steps.
- `learning_prerequisites`: concepts the reader may need before the item is useful.
- `inferences`: system judgments that are not direct facts.
- `forecasts`: watch points and trigger conditions.
- `qa_findings`: skeptical QA blockers and rubric scores.
- `render_hints`: how the final product should display the item.

Research invention fields:

- `research_problem_reframe`: converts the signal into a falsifiable research question.
- `novelty_gap_map`: gaps, ignored variables, missing baselines, and unresolved scientific questions.
- `method_transfer_candidates`: where the method or mechanism can transfer beyond the original item.
- `invention_hypotheses`: at least three testable hypotheses for high-value items.
- `experiment_blueprints`: smoke-test, reproduction, and extension experiments.
- `implementation_architecture`: data, code, model, metric, artifact, and interface plan.
- `personal_research_fit`: why this matters for the user's research, StudyOS, projects, or model work.
- `failure_modes`: how the idea can fail and what evidence would falsify it.
- `next_build_tasks`: concrete build or experiment tasks for the backlog.

## Specialist Lanes

Daily heavy analysis should use these lanes for top clusters:

- `contextual_excavation_gate_agent`: decides whether an item deserves deep excavation and how to excavate it. It explicitly rejects single-item analysis as insufficient for valuable signals.
- `source_coverage_agent`: checks source diversity and missing evidence.
- `paper_research_agent`: handles papers, methods, citations, benchmarks, and reproduction.
- `people_graph_agent`: handles people, labs, affiliations, coauthors, X/blog/project relationships.
- `platform_product_agent`: handles models, APIs, runtime, developer workflow, and product implications.
- `community_signal_agent`: handles X, forums, Zhihu, HN, and commentary-only signals.
- `market_finance_agent`: handles equities, crypto, rates, tax/accounting, capex, layoffs, and market catalysts.
- `teaching_agent`: predicts missing background and writes learning prerequisites.
- `skeptical_qa_agent`: separates fact, commentary, inference, forecast, and private prior.
- `synthesis_forecast_agent`: writes synthesis, watch points, and forecast triggers.
- `lab_strategy_agent`: tracks lab/team strategy through official sources, papers, talks, jobs, repos, and researcher channels.
- `paper_lineage_agent`: follows prior work, method inheritance, citation/follow-up candidates, benchmarks, datasets, and code.
- `reproduction_planner_agent`: turns a paper or event into a minimal experiment with data, code, compute, and metrics.
- `insight_mining_agent`: extracts latent connections, contradictions, weak signals, and opportunity vectors.
- `exploration_planner_agent`: converts missing evidence into queued or candidate exploration tasks.
- `research_problem_reframer_agent`: turns a signal into a scientific or engineering research problem.
- `novelty_gap_miner_agent`: finds overlooked variables, missing baselines, and unresolved questions.
- `method_transfer_agent`: maps a method to adjacent domains, models, experiments, or user projects.
- `experiment_designer_agent`: designs one-day, one-week, and one-to-two-month experiments.
- `implementation_architect_agent`: compiles the concrete data/code/model/metric architecture.
- `scientific_skeptic_agent`: checks innovation, falsifiability, and whether the idea is just template prose.
- `personal_research_advisor_agent`: maps the idea to the user's learning and research trajectory.

The lanes produce structured JSON. The final report consumes their combined artifact.

## Contextual Excavation Gate

A valuable article, post, paper, or event must not be analyzed as an isolated text.
For expert-written material, the visible artifact is only a compressed expression
of a broader knowledge state: prior papers, lab strategy, collaborators, private
experiments, adjacent fields, market constraints, omitted assumptions, and
unwritten context. The system must break that text-level information barrier
before producing a formal judgment.

The `contextual_excavation_gate_agent` runs before the deeper lanes. It decides:

- whether the signal has enough potential value to justify deeper excavation
- whether the current evidence is too single-source or metadata-only
- which context must be collected before synthesis
- which excavation mode should be used
- which next exploration tasks should be queued

Required outputs:

- `excavation_value_score`
- `risks`, including `single_item_information_barrier` when evidence is too narrow
- `context_requirements`
- `excavation_modes`
- `tasks`
- `decision`

Default context requirements:

- author or lab prior knowledge
- paper lineage and adjacent work
- cross-source validation
- historical topic timeline
- mechanism and reproduction context
- people/lab graph backfill when relationships are unresolved
- public validation when a private source is only an interest prior

Default excavation modes:

- contextual backfill before synthesis
- author/lab strategy mapping
- paper lineage search
- adjacent topic search
- contradiction and counterfactual check
- reproduction or experiment probe
- opportunity vector mining

This gate intentionally separates “worth digging” from “already well evidenced.”
A signal can be valuable precisely because it is early, compressed, or isolated.
In that case the correct decision is not to discard it; the correct decision is
`contextual_backfill_first`.

## Information Neurons

The system treats a valuable information item as a neuron inside a larger
intelligence graph, not as a standalone article or post.

One information neuron can:

- receive many incoming synapses from source evidence, prior papers, people,
  labs, projects, market/policy signals, and private interest priors
- activate neighboring neurons when it shares evidence or concepts with adjacent
  topics
- emit outgoing branches as exploration tasks, hypotheses, reproduction probes,
  or report sections
- be catalyzed by nearby activated topics, high-trust people, repeated lab
  signals, or cross-source validation
- enter a refractory/noisy state when the signal is mostly commentary, private
  prior, duplicated, or not yet grounded

The current implementation materializes this layer as:

- `information_neurons`: topic/event/entity activation state
- `information_synapses`: incoming evidence, outgoing exploration branches,
  outgoing hypotheses, and catalyst links
- `information-neurons.jsonl`: run trace for inspection

For the broader system-level architecture, see
`docs/architecture/adaptive-intelligence-graph-v2.md`.

This layer makes the research process closer to:

```text
signal neuron
-> accepts synaptic context
-> activates or stays watchlisted
-> catalyzes adjacent neurons
-> emits exploration branches
-> receives new evidence from those branches
-> updates activation state
```

The point is not to use neural-network math literally. The point is to prevent
the system from treating intelligence as a flat list. A good item should reshape
the local graph around it.

## Report Gate

Formal report products use a hard gate:

- No `analysis_artifact`: the item goes to Watchlist/backlog.
- Missing source URL: no formal conclusion.
- X-only/private-only evidence: commentary or private prior only.
- Paper signal without a walkthrough: Watchlist/backlog.
- Finance signal without a catalyst chain: Watchlist/backlog.
- Skeptical QA blocker: Watchlist/backlog unless the report explicitly frames it as unverified.

Dashboard metadata such as source type, score, candidate status, and fact tag stays in WebUI or debug appendices. The private note should read like an intelligence research report, not an admin table.

## Quality Rubric

The rubric lives in `config/analysis-rubrics.yaml`.

Core dimensions:

- source grounding
- mechanism depth
- background teaching value
- graph linkage
- cross-domain connection
- implementation usefulness
- uncertainty handling
- forecast specificity
- fact/commentary separation
- paper walkthrough quality
- innovation potential
- experiment specificity
- personal research fit
- method transfer quality
- falsifiability

The default pass threshold is `0.70`. Passing the rubric does not mean the claim is true; it means the item is ready to be rendered as a sourced analysis section.

## Output Shape

Top daily items should render as research cards:

1. Title
2. Core analysis paragraph
3. Event and background
4. Technical, paper, proof, mechanism, or market-catalyst explanation
5. People, labs, institutions, papers, projects, and market links
6. Lab strategy, paper lineage, reproduction plan, latent connections, and opportunities
7. Research problem, novelty gap map, method transfer, and invention hypotheses
8. Experiment blueprints and implementation architecture
9. Concrete learning, reproduction, experiment, or implementation path
10. Next exploration/build tasks, unverified points, and watch triggers
11. Source links
12. Collapsed English block for Obsidian private daily notes

The reader-facing report can be long. Brevity is not the priority for top items; depth, traceability, and learning value are.
