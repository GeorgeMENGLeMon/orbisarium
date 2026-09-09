---
name: getinfo-analysis-first-writer
description: Use when writing or reviewing GetInformation daily briefs, Research Briefs, Obsidian notes, paper explainers, people/lab analysis, finance links, or any formal intelligence report that must be based on analysis artifacts rather than raw signals.
---

# GetInformation Analysis-First Writer

Use this skill before writing any formal GetInformation report.

## Contract

Never render a formal report directly from `signal_events`, collector summaries, titles, or shallow routed items. First create or read an `analysis_artifact` for each top item or topic.

Required chain:

```text
evidence pack -> question tree -> specialist lanes -> skeptical critique -> analysis_artifact -> renderer
```

If the artifact is missing or fails the rubric, move the item to Watchlist/backlog instead of writing a polished conclusion.

## Required Artifact Fields

Each analysis artifact should contain:

- `source_evidence_ids` and original source links
- `question_tree`
- `research_context`
- `mechanism_explanation`
- `paper_walkthroughs`
- `people_graph_notes`
- `finance_policy_links`
- `lab_strategy`
- `paper_lineage`
- `reproduction_plan`
- `latent_connections`
- `hypotheses`
- `contradictions`
- `opportunity_vectors`
- `next_exploration_tasks`
- `implementation_steps`
- `learning_prerequisites`
- `inferences`
- `forecasts`
- `qa_findings`
- `render_hints`

## Writing Shape

For every important item, write as a research report card:

1. Title
2. Core analysis paragraph
3. Event and background
4. Technical, paper, proof, mechanism, or market-catalyst explanation
5. People, labs, papers, projects, institutions, and market connections
6. Lab strategy, paper lineage, reproduction plan, latent connections, hypotheses, and opportunities
7. Concrete learning, reproduction, experiment, or implementation path
8. Next exploration tasks, unverified points, and watch triggers
9. Source links
10. Collapsed English block when rendering the private Obsidian daily

Do not include dashboard fields such as source type, score, status, fact tag, or candidate state in the private reading layer. Those belong in WebUI/debug appendices.

## Depth Rules

- Paper items must include abstract reading strategy, prerequisites, method/architecture map, innovation analysis, and an extension or reproduction path.
- Research/lab items must explain whether the signal is a one-off item or part of a lab strategy, and list what evidence would confirm that strategy.
- Every high-value item should leave next exploration tasks so the system can keep digging instead of ending at a polished note.
- Formal reasoning/math items must explain the problem, needed definitions, proof/search strategy, verification route, and how the pattern can transfer to algorithms, optimization, or other domains.
- Finance items must connect market movement to catalysts such as rates, liquidity, tax/accounting treatment, headcount, capex, cloud/GPU contracts, shareholder pressure, and AI industry implications.
- X/forum/private items are commentary or private priors unless cross-validated by public evidence.
- Forecasts must include triggers that can confirm or falsify the judgment.

## Quality Gate

Use `config/analysis-rubrics.yaml`. A top item needs:

- original source grounding
- mechanism depth
- background teaching value
- graph linkage
- implementation usefulness
- uncertainty handling
- source/fact/commentary separation

When any hard blocker appears, do not turn the item into a formal report section.
