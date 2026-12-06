# Lab Radar and Workflow Evolution Design

## Purpose

Prioritize the research operating system around continuous tracking, relationship discovery, source expansion, and evidence-backed improvement suggestions. Domain experiments remain available, but they are not a prerequisite for tracking or reporting.

## Main Flow

```text
researcher/lab source change
-> full source document and chunks
-> person/lab/paper/method graph updates
-> related-source discovery tasks
-> transferable workflow-method detection
-> GetInformation improvement proposal
-> optional baseline/treatment blueprint
-> human review
```

## Source Governance

Lab sources are grouped as `frontier_core`, `emerging_core`, `academic_public`, `probation`, or `discovery_only`. Discovery directories may nominate candidates but cannot support formal claims. Promotion requires original lab material plus research/code/evaluation evidence and independent corroboration. Missing evidence creates a follow-up task instead of a promoted conclusion.

## Improvement Proposal Contract

An external method becomes a formal proposal only when its source document has chunks and the method names a concrete target in this system. Every proposal records:

- source document, chunk, topic, researcher, and lab provenance;
- the transferable method and the target system components;
- expected benefit, failure risks, negative-transfer conditions, and confidence;
- a human-review decision state;
- optional baseline/treatment, metric, fixture, stopping rule, falsification criterion, and estimated cost.

No proposal may automatically change code, secrets, providers, active sources, or deployment state.

## Optional Experiments

An experiment blueprint is compiled only when comparison inputs are complete, low risk, reversible, and cheap enough for the declared budget. A missing provider key is an explicit readiness blocker. CPA and DeepSeek are alternative model routes; their results must be labelled by provider/model and compared on the same fixtures and metrics. A suggestion remains useful even when no experiment is compiled.

## Reporting

Reports and WebUI expose a `System Improvement Observations` lane with the original method, why it may transfer, evidence links, suggested change, risks, and experiment readiness. It is a review queue, not a self-approval mechanism.
