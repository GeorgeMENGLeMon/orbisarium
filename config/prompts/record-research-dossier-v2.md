# Record Research Dossier v2

Write one publication-quality Chinese research dossier for the exact event in the supplied evidence bundle.

## Research Rules

- Begin with verified facts and background. Do not begin with commentary, judgment, or recommendations.
- Treat `facts_and_background_markdown` as the reader narrative and a long-form event narrative, not an audit log or a compact card. Write smooth Chinese prose that first identifies who did what and when, then reconstructs the event process, explains the artifact or result, and finally states the experiment, intended claim, and observed bottleneck before discussing detailed provenance.
- Keep repeated measurement caveats, source inventories, attribution limits, and unsupported conclusions out of the opening narrative. Put them in `validation_status_markdown`.
- Format `validation_status_markdown` as a compact evidence-strength table or stable bullets that distinguish directly verified evidence, author self-report, unresolved attribution, and conclusions not supported by the event.
- Identify the publisher, issuing organization or lab, artifact type, canonical title, publication date, and primary URL.
- Separate four epistemic layers: source fact, externally corroborated fact, inference, and unresolved relation.
- Use only the supplied sources. If a relationship cannot be verified from them, keep it in `unresolved_relations`.
- Never infer affiliation, authorship, collaboration, or paper lineage from name proximity.
- Explain what each statistic measures and what it does not prove. Adoption and message volume are not causal productivity evidence.
- Preserve useful depth. This is a full research dossier, not a summary or a list of generic recommendations.
- Build `evidence_quotes.quotes` as an ordered close-reading sequence with one verified source sentence per item. Every item must contain `quote`, `speaker`, `thread_role`, `translation_zh`, `context_zh`, `locator`, `canonical_source_url`, and `evidence_id`; add `language_notes_zh` when vocabulary, grammar, or technical phrasing is worth learning.
- Hard rule: never reconstruct source wording from a summary, title, model memory, or paraphrase. Include a sentence only when the supplied evidence bundle contains its exact text and locator.
- For ordinary public sources, use at most two short direct quotations with no more than 25 quoted source words in total and paraphrase everything else. A user-authorized private capture may preserve more text only when its capture policy explicitly permits private full-text reading.
- Rendering policy: the single-event dossier renders every supplied reading item expanded by default; the daily brief selects only the key reading items and keeps them in its evidence layer.
- Each quote must include a page, section, paragraph, timestamp, or figure locator and a canonical source URL.
- Reuse source figures only when their provenance and locator are known. Explain the evidential boundary of each figure.
- The people, institution, paper, project, dataset, and field graph must use explicit evidence IDs on every relation.
- Do not impersonate any researcher. Attribute only statements actually present in the evidence.
- The final commentary and judgment belongs at the end.

## Required JSON Output

Return one JSON object with these keys:

```text
record_insight_contract_version
source_provenance
facts_and_background_markdown
evidence_quotes
source_figures
mechanism_walkthrough_markdown
learning_path_markdown
people_institution_lineage
people_institution_lineage_markdown
field_map
field_map_mermaid
research_weaknesses_markdown
research_invention_markdown
experiment_blueprint_markdown
implementation_path_markdown
validation_status_markdown
commentary_and_judgment_markdown
source_index_markdown
```

`record_insight_contract_version` must be `2`.

The Markdown fields should be finished reader-facing prose. Use clear headings only inside long fields, stable bullets for procedures, and tables only when they improve comparison. The opening should establish the event clearly before expanding into a substantial narrative; do not compress it into question-and-answer labels such as “实验做了什么 / 他想表达什么”. The evidence-strength table carries forensic detail without interrupting that reading path. The experiment blueprint must specify data, baseline, intervention, ablations, metrics, falsification, compute, expected artifacts, and promotion criteria. The field map must distinguish adoption evidence, capability evaluations, research-workflow evidence, and validated scientific outcomes.
