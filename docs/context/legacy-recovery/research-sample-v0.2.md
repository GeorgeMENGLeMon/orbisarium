# Recovered Research Sample V0.2

Reviewed: 2026-10-13. This is a **public-reference paraphrase**, not a canonical
Library import, fresh web verification or independently reproduced result.
Private questions, personal research proposals, historical model answers and raw
article/report bodies are deliberately absent from Git.

## Three Useful Research Mechanisms

### Kernel Design Agents: Contract, Correctness, Measurement

The stored primary repository documents describe a reusable agent workflow:
define inputs/outputs, constraints, validation and promotion criteria; inspect
the task workspace; turn a draft into a plan; implement a candidate; validate;
measure; record a keep/revise/reject decision. The generic repository explicitly
excludes task-specific data, evaluators, implementations and benchmark logs.
Finding this repository therefore does not establish contest performance or
reproduction readiness.

The useful distinction is **workflow documentation versus an executable research
package**, and correctness reference versus performance baseline. Before reusing
the flow, obtain the actual workload, validator, baseline, environment and timing
rules. No ownership, affiliation or contest-results claim is adopted here.

Sources: [Agent Flow](https://github.com/mit-han-lab/kernel-design-agents/blob/main/docs/agent-flow.md),
[Agent Instructions](https://github.com/mit-han-lab/kernel-design-agents/blob/main/CLAUDE.md),
[Prompt Templates](https://github.com/mit-han-lab/kernel-design-agents/blob/main/prompts/README.md).
Stored transcript locators were recovered from capture metadata and body `Source`
lines because the outer document locator was aliased incorrectly. The original
rows remain unchanged; exact repository revisions were not recorded in those URLs.

### A-SR: Route Process Evidence, Not Just More Agents

The stored arXiv v2 method routes executable feedback and process memory to
Generator, Analyst, Simplifier and Reviewer roles sharing a backbone. An initial
profiling phase precedes protocol selection and online role-utility adaptation.
Training-free runtime adaptation is distinct from later LoRA trajectory
distillation.

Its 45-task ablation reports validation/OOD Acc of 24.44/24.44 for fixed role
rotation, 28.89/33.33 for Static and 31.11/35.56 for online coordination. These
are **author-reported percentages**, not GetInformation measurements or an
independently replicated causal effect. NMSE and OOD results do not show uniform
dominance. Cost parity, seed uncertainty, controller transfer and comparison with
a unified baseline receiving equivalent feedback remain important checks.

Reuse the separation of process feedback, state, roles and memory views. Do not
infer that increasing the number of agents necessarily improves a workflow.
Source: [A-SR, arXiv:2608.04872v2](https://arxiv.org/abs/2608.04872v2), method,
Table 3 and limitations; all 18 stored full-text chunk hash prefixes matched.

### AV-AIVAT: Efficiency And Statistical Certification Are Different

The stored paper combines variance-reduced game outcomes with confidence
sequences. Predictable value updates must not use the current hand in its own
correction. Exact bounded-stream certification additionally requires an
independently justified corrected-payoff bound; the asymptotic interval has
different assumptions.

The paper reports a median HUNL variance ratio of 54.4 and an AsympCS stopping
ratio of 74.17 across 15 runs; the descriptive EB-CS ratio is 1.365 across 14
evaluable runs. The paper explicitly distinguishes these scopes. A speed claim
is not automatically a finite-sample coverage guarantee. The reported results
remain source-attributed, not locally reproduced; raw official trajectories and
authenticated execution artifacts were not recovered in this pass.

Reuse the explicit stopping-rule and release-log requirements, not a blanket
"74x certified" conclusion. Source:
[AV-AIVAT, arXiv:2608.06362v1](https://arxiv.org/abs/2608.06362v1), Sections 3–9
and Table 1. Seventeen historical chunk hash prefixes replay from the recovered
archive text. Three PostgreSQL text projections contain NUL-to-U+FFFD substitutions;
the unchanged historical hashes agree with the archival pre-projection text.
PDF bytes, theorem correctness and experimental replication are not claimed.

## What Was Actually Recovered

The local private digest has five research items, not just the earlier eight
engineering-index entries. It explains source evidence, mechanisms, experimental
designs, observed versus author-reported results, unresolved questions and reuse
decisions. Its supporting packet includes seven source documents, four selected
analysis records, private question answers, exact experiment/evaluation bindings,
and two readable historical Research Briefs.

Local-only paths, relative to the repository:

- `artifacts/recovery/storage-legacy-v02/research-digest.private.zh.md`
- `artifacts/recovery/storage-legacy-v02/questions.private.md`
- `artifacts/recovery/storage-legacy-v02/evidence/`
- `artifacts/recovery/storage-legacy-v02/recovered-texts/`

These are ignored owner-only files, **not GitHub downloads**. The restored
records are not all individually reviewed: the full table export identifies the
population, while the digest is a bounded high-value sample. Historical `pass`,
`answered` and `rendered` labels are not evidence that research was completed.
Two restored Briefs lacked historical content hashes; their archive paths and
stored byte sizes agree, and fresh hashes were recorded without inventing prior
hash verification.

[Machine-readable public source summaries](research-sample-v0.2.json) contain
only source-bound paraphrases. [Cleanup readiness](../../operations/test-output-cleanup-readiness-v0.2.md)
is a separate approval-dependent operation; this recovery changed no domain facts.
