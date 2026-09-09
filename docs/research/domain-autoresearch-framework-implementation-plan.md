# Domain AutoResearch Framework Implementation Plan

## Summary

This plan turns the `Actual Research Methodology Registry` into a real GetInformation implementation path.

The key shift is:

```text
methodology notes
-> reusable research operators
-> module-specific metrics
-> candidate mutations
-> guarded experiments
-> keep/revert/proposal decisions
```

The project already has the generic loop:

```text
experiment_blueprints
-> experiment_runs
-> result_evaluations
-> experiment_decisions
-> follow-up exploration_tasks
```

The missing layer is domain-specific AutoResearch for:

- Collector AutoResearch
- Report AutoResearch
- Research Invention AutoResearch
- Expert Lens AutoResearch
- Skill Factory AutoResearch

## Methodology Registry Interface

Source of truth:

```text
config/actual-research-methodology-registry.yaml
```

Each entry records:

```text
actual_role
primary_methodology
primary_sources
core_loop
evaluation_metric
transfer_to_getinformation
implementation_tasks
```

This is not a persona registry. It records methods people or teams actually proposed, then maps them into GetInformation engineering loops.

## Required Runtime Additions

### 1. Metric Registry

Create:

```text
config/autoresearch-metrics.yaml
```

Required domains:

```text
collector
report
research_invention
expert_lens
skill_factory
```

Each metric should define:

```text
metric_id
domain
direction: higher_is_better | lower_is_better
baseline_window
minimum_delta
input_tables
artifact_sources
calculation_method
blocking_threshold
```

### 2. Baseline Store

Add persistent records:

```text
autoresearch_baselines
autoresearch_metric_observations
```

Purpose:

- Preserve previous module performance.
- Compare candidate mutations against a known baseline.
- Prevent "looks better" from replacing measured improvement.

### 3. Mutation Generator

Add:

```text
src/getinfo/intelligence/autoresearch_mutations.py
```

Mutation types:

```text
collector_parser_patch
collector_fallback_change
source_registry_proposal
report_renderer_prompt_patch
report_rubric_patch
research_invention_lane_patch
expert_lens_retrieval_config_patch
expert_lens_debate_prompt_patch
skill_instruction_patch
skill_eval_fixture_patch
```

All mutations are proposal-first. They must not directly edit production secrets, providers, active sources, or deployed code.

### 4. Task Recommender

Add:

```text
src/getinfo/intelligence/autoresearch_recommender.py
```

Inputs:

- failed runs
- report promotion gates
- experiment decisions
- source health
- expert lens depth reports
- skill factory proposals
- user feedback

Output:

```text
recommended_autoresearch_tasks
```

Each task:

```text
task_id
domain
objective
metric_id
baseline_ref
mutation_type
risk_level
expected_value
estimated_cost
required_acceptance
```

### 5. Domain Contracts

Add or extend contracts:

```text
contracts/autoresearch-daily.yaml
contracts/autoresearch-weekly.yaml
```

Daily:

```text
observe metrics
recommend tasks
generate low-risk mutations
compile executable experiments
execute guarded experiments
decide keep/revert/proposal
```

Weekly:

```text
aggregate results
rank proposals
write StudyOS review note
produce patch bundle queue
```

## Domain Designs

### Collector AutoResearch

Metrics:

```text
collector_success_rate
source_failure_rate
source_coverage_score
document_chunk_quality
duplicate_rate
fallback_recovery_rate
```

Mutations:

```text
parser extraction rule
fallback order
source registry candidate
retry/backoff config
dedupe canonicalization rule
```

Acceptance:

- Fixture parse test passes.
- Source failure rate does not increase.
- Document chunks increase or quality improves.
- No private source leaks into public layer.

### Report AutoResearch

Metrics:

```text
analysis_depth_score
topic_alignment_score
experiment_specificity_score
empty_phrase_rate
source_link_coverage
dashboard_metadata_leak_count
```

Mutations:

```text
renderer structure patch
analysis rubric patch
prompt/context pack patch
watchlist downgrade rule
source index rendering fix
```

Acceptance:

- Report fixture has no dashboard metadata leakage.
- Top item has source links, mechanism, research idea, experiment blueprint.
- Topic mismatch score improves.
- Empty phrase rate drops.

### Research Invention AutoResearch

Metrics:

```text
hypothesis_novelty_score
falsifiability_score
blueprint_executability_score
implementation_specificity_score
personal_research_fit_score
```

Mutations:

```text
lane prompt patch
blueprint compiler patch
method transfer template
experiment execution adapter
hypothesis ranking rule
```

Acceptance:

- At least one hypothesis compiles into `deterministic_metric`, `python_script_smoke_test`, or `pytest_smoke_test`.
- Each experiment has dataset, baseline, candidate, metric, compute estimate, falsification criteria.

### Expert Lens AutoResearch

Metrics:

```text
lens_divergence_score
evidence_backed_lens_score
cross_lens_experiment_count
combined_experiment_quality
hat_swapping_penalty
```

Mutations:

```text
lens selector config
expert corpus retrieval config
cross-lens debate prompt
critic rubric
corpus expansion task
```

Acceptance:

- Lens outputs cite corpus/source chunks.
- At least 3 lenses produce non-overlapping research objects.
- Debate outputs consensus, disagreement, blind spots, rejected claims, and combined experiments.

### Skill Factory AutoResearch

Metrics:

```text
skill_eval_pass_rate
workflow_success_rate
repair_reuse_score
manual_intervention_reduction
promotion_reversal_rate
```

Mutations:

```text
skill draft
skill instruction patch
skill eval fixture
workflow routing rule
repair template
```

Acceptance:

- Skill candidate has eval fixture.
- Candidate improves at least one workflow metric.
- Proposal requires human approval.
- No skill auto-promotes to active without review.

## Implementation Order

1. Add metric registry and tests.
2. Add baseline store schema and observation writer.
3. Add autoresearch recommender.
4. Implement report autoresearch first because report fixtures already exist.
5. Implement research invention executable blueprint improvements.
6. Implement collector autoresearch with fixtures and source health.
7. Implement expert lens autoresearch.
8. Implement skill factory autoresearch.
9. Add WebUI AutoResearch dashboard panel.
10. Add `scripts/autoresearch_acceptance.py`.

## Acceptance Criteria

- Registry loads and every entry has actual role, source URL, core loop, metric, and transfer pattern.
- Metric registry covers five domains.
- Baseline store records at least one baseline per domain.
- Recommender writes at least five ranked `recommended_autoresearch_tasks`.
- At least one domain generates a mutation proposal.
- At least one mutation compiles into an executable experiment.
- Experiment decision loop records keep/revert/proposal.
- WebUI exposes metrics, baselines, decisions, and recommendation queue.
- Full pytest passes.
- VPS smoke contract passes.
