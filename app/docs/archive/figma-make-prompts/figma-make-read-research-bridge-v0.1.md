# Figma Make: Grounded Reading And Research Bridge

Prepared 2026-10-08. Continue the existing Make file; do not start a replacement
design. This prompt is a prototype handoff, not a new frozen domain contract or
approval to alter the Approved Visual Spec.

## How To Use

Use the working branch **`codex/workbench-learning-01`**, not the older `main`.
CPA routing and real-tool acceptance are checkpointed at **`ecfa7ea`**; subsequent
diagnostic documentation may be newer. Use repository files or attach the packet
below if Make cannot access the branch. Do not assume a local filesystem link or
localhost API is reachable from Make.

Existing Make file:
<https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan>

Attach/read:

- [Portable design packet](../ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json)
- [Packet resolution guide](../ui-grounded-fixtures/model-v0.1/design-handoff/README.md)
- [Frozen TypeScript read models](../../contracts/ui-read-model-v0.1.ts)
- [Application/read API guide](../application-tool-foundation-v0.1/README.md)
- [Real CPA acceptance receipt](../model-tool-acceptance-v0.1/cpa-responses-update.json)
- [Latest operational diagnosis](../model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.md)

The older `agent-run-fixture.json` records a historical campaign; do not label it
the latest runtime result. Operational receipts are not canonical research data.

## Paste Into Make

```text
Continue our existing GetInformation Figma Make project.
This is a grounded-data and interaction-validation pass, NOT a redesign.

FIRST inspect the current Make code/screens and the supplied repository files.
Do not assume the September scaffold/Plan status is still current.
If you cannot read a required file or approved frame, name the missing input and
ask for it. Do not fabricate its contents or replace the approved design.

REPOSITORY
GeorgeMENGLeMon/my-information-research-lab
Branch: codex/workbench-learning-01 (not main).

READ FIRST
docs/context/getinformation-chat-handoff.md
docs/context/getinformation-source-index.md
docs/architecture/figma-visual-source-of-truth.md
docs/architecture/ui-backend-contract-v0.2.md
docs/contracts/ui-read-model-v0.1.ts
docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/README.md
docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json
docs/context/application-tool-foundation-v0.1/README.md
docs/context/model-tool-acceptance-v0.1/cpa-responses-update.json
docs/context/model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.md

VISUAL AUTHORITY
Figma Design file: ZW3xEOqpb1UXUdXSzm0rwG
Page: 07 - Approved Visual Spec (70:2).
Stream: 70:7. Library: 70:123. Rules: 70:242.
Reference pack 80:57 is read-only.
Preserve approved composition, pane widths, hierarchy, spacing, typography,
colors, borders, density, and motion. Do not apply a new theme or copy another
product. Product Feel v0.3 is exploration history, not authority to override
these approved frames. All application UI copy is English.

SCOPE
Make one coherent read-only journey work inside the existing surfaces:
Library search "ReAct" -> select Work/Concept -> inspect local connections ->
open relation/evidence -> read the included source excerpt -> return to the
same object, query, graph center, and reading position.
Do not create new primary destinations or a separate generic chatbot page.
Keep Stream chronological, Library semantic, Reader primary, Context/Evidence
local. Preserve the existing timeline spine and right-side unread indicator.

DATA ADAPTER
Use the supplied self-contained JSON packet through a small fixture adapter,
not direct production API calls. Do not change ui-read.v0.1 or create a second
truth store. Resolve objects within their dataset namespace.
Existing opt-in GET routes are /api/v1/research/{dataset}/...; they are a later
integration boundary, not proof of a deployed backend or an accessible URL.
Do not use frontend API keys, CPA endpoints, cookies, or credentials.

SEARCH
Render Matches, Related, and Mentioned in as separate groups.
Use object.kind, matchReason, matchedField, snippet, and action exactly.
Canonical matches must not be visually flattened together with text mentions.
Execute the supplied navigation action; never guess an identity from a label.

PROFILE AND GRAPH
Exercise rich and sparse real profiles; no invented portrait, role, affiliation,
work, publication date, current fact, or source success.
Resolve currentFactRefs to exact assertion revisions. Show asOf/freshness;
unknown validTo does not establish a current affiliation.
Use LocalNeighborhood groups Core/Network/Context/History as query projections,
not ontology classes or confidence rings. Inspect inclusionReason and
relationContext, including verification, evidence, and temporalStatus.
Maintain factual / semantic / research-hypothesis edge distinctions; a candidate
factual relation is still factual, not a hypothesis. Do not add edges from
co-occurring names. A valid one-node graph is better than invented neighbors.

READER AND EVIDENCE
The packet contains audited excerpts, not full article bodies. Honor
bodyAvailability and body:null. Show the excerpt and original-source action;
do not claim a complete paper is included or read hidden local paths.
Clicking evidence changes only the secondary inspector, preserving the Reader.
Missing evidence, date, profile field, question, and body must have truthful,
quiet states. A September observation is not today's publication.

GROUNDED VS SYNTHETIC
Keep datasets.grounded and datasets.synthetic separate and visibly labeled.
Use the fictional positive case to test all four neighborhood groups, canonical
profiles, temporal changes, ResearchQuestion revisions, and cross-entity Threads.
Never place fictional affiliations or questions on real profiles.
The grounded ReAct case has no stored canonical ResearchQuestion. A pending
model proposal must not be presented as an existing saved question.

MINIMAL AI INTERACTION: PLAN ONLY UNLESS ALREADY APPROVED
Map a contextual "Ask about this" interaction to existing approved components.
Do not alter approved screens or build a new chat workspace without approval.
Propose the smallest interaction for this task:
"Find ReAct in my Library, explain what it is, show the strongest evidence-backed
connections, and identify one unresolved research question worth preserving."
The model can search/read Library tools and create pending proposals. It cannot
directly promote a fact, affiliation, identity merge, or canonical relation.

Use saved acceptance receipts, not invented successful output, to prototype:
searching -> reading sources -> proposing -> awaiting approval / partial failure.
The latest real result must come from the operational diagnosis supplied above.
Keep it distinct from historical failures. Do not combine separate successful
probes into an end-to-end PASS. Missing validated final answers remain missing.
If the run fails after proposals exist, retain those proposals and source links
without marking the whole research task complete. Draft is not Verified.
An approval-required action stays paused; do not auto-approve it.
There are currently no HTTP AI-run or approval-command endpoints. Any run playback,
retry, or approval interaction in Make must be explicitly simulated, never a
pretended live backend integration. Keep simulated runs separate from real receipts.
Show concise stage/tool-result summaries on demand, never hidden chain-of-thought.
Citations must open the referenced evidence/object, not merely look clickable.

FIRST RESPONSE
Before Build, return:
1. Current approved components that can be reused unchanged.
2. Exact fixture cases/IDs and their data-to-component mapping.
3. Missing inputs or actual contract contradictions, if any.
4. A minimal read-only prototype plan and a separate proposed AI interaction.
5. Loading / empty / sparse / historical / failure / approval-required states.
6. What remains simulated versus backed by existing read APIs or live receipts.

Do not reopen architecture, redesign the UI, start monitoring/crawling, add cloud
services, or fabricate complete research results. Wait for approval before Build.
```
