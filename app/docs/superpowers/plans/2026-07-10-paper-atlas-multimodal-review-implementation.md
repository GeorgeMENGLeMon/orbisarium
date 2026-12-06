# Paper Atlas and Multimodal Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an evidence-backed Paper Atlas and a bounded multimodal evaluator-optimizer loop so every important paper can be understood as part of a research lineage, visualized accurately, connected to executable experiments, and revised repeatedly before publication.

**Architecture:** Paper facts and relationships are stored as typed, evidence-backed records and compiled into a portable `PaperAtlasArtifact`. GPT-5.6 or another capable route performs semantic relation mining, novelty analysis, question generation, and explanatory-media work through the shared dossier harness; deterministic renderers preserve factual graph accuracy, while a separate multimodal review state machine critiques and revises text, screenshots, diagrams, and generated images.

**Tech Stack:** Python 3.11+, Pydantic, PostgreSQL 16, NetworkX-compatible graph algorithms behind a local interface, FastAPI, React 19, TypeScript, Cytoscape.js, SVG, Playwright, Pillow, Obsidian Markdown, and capability-based GPT-5.6/OpenAI-compatible model adapters.

## Global Constraints

- Tasks 1-6 run after master-plan Tasks 4, 5, 8, 9, 10, and 11. Master-plan Tasks 15-18
  create the shared API, WebUI, renderer, and integration files. Tasks 7-8 then modify and
  validate those files; they do not create a second implementation. The live Golden Dossier
  checkpoint runs only after Task 8 completes.
- The full workflow must work with one strong reasoning and vision-capable model; multiple model providers are optional.
- Interactive ChatGPT/Codex access is not treated as an unattended VPS API. Missing programmable capability creates a queued or blocked receipt.
- Every factual node and edge requires evidence IDs; computed and AI-inferred relations must remain visibly distinct from explicit bibliographic facts.
- Generated images explain research but never establish paper identity, citation, authorship, result, or lineage.
- Formal text and visual artifacts require an initial draft plus at least two completed critic/revision rounds; the configurable maximum is five.
- An exhausted review budget with unresolved critical blockers produces `failed_quality_gate` or `completed_with_gaps`, never `completed_validated`.
- Review prompts, model identity, input evidence IDs, candidate hashes, screenshots, rubric scores, revision instructions, and selection decisions are preserved without secrets or private full text.
- Paper Atlas artifacts and review receipts are portable JSON; HTML/SVG/PNG are projections that can be regenerated.
- All implementation follows TDD and keeps modules focused; no new monolith may exceed 800 lines without a documented split decision.

---

### Task 1: Add the Paper Atlas Domain Model and Persistence

**Files:**
- Create: `src/getinfo/paper_atlas/__init__.py`
- Create: `src/getinfo/paper_atlas/models.py`
- Create: `src/getinfo/paper_atlas/repository.py`
- Create: `src/getinfo/storage/migrations/0004_paper_atlas.sql`
- Create: `tests/paper_atlas/test_models.py`
- Create: `tests/paper_atlas/test_repository.py`
- Modify: `pyproject.toml`

**Interfaces:**
- Produces: `PaperNode`, `PaperEdge`, `PaperCluster`, `PaperAtlasArtifact`, `PaperAtlasRepository`.
- Consumes: dossier IDs, entity IDs, document/chunk evidence IDs, and immutable timestamps.

- [ ] **Step 1: Write failing graph-integrity tests**

```python
def test_factual_edge_requires_evidence_and_hypothesis_is_visibly_typed() -> None:
    with pytest.raises(ValueError, match="evidence_ids"):
        PaperEdge(
            id="edge-1",
            source_id="paper-a",
            target_id="paper-b",
            relation="cites",
            claim_type="fact",
            confidence=1.0,
            evidence_ids=(),
            discovery_method="reference_parser",
        )

    edge = PaperEdge(
        id="edge-2",
        source_id="paper-a",
        target_id="opportunity-x",
        relation="possible_method_transfer",
        claim_type="hypothesis",
        confidence=0.58,
        evidence_ids=("chunk-9",),
        discovery_method="ai_inference",
    )
    assert edge.visual_style == "dotted"
```

- [ ] **Step 2: Run the focused tests and confirm failure**

Run: `python3 -m pytest tests/paper_atlas/test_models.py -v`
Expected: FAIL because `getinfo.paper_atlas.models` does not exist.

- [ ] **Step 3: Implement immutable typed records**

Add `pydantic>=2.8` to project dependencies before introducing the records below.

```python
class PaperEdge(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    source_id: str
    target_id: str
    relation: Literal[
        "cites", "extends", "contradicts", "replicates", "compares_to",
        "uses_method", "uses_dataset", "uses_benchmark", "implements",
        "shared_author", "same_lab", "bibliographic_coupling", "co_citation",
        "semantic_neighbor", "method_dependency", "possible_method_transfer",
    ]
    claim_type: Literal["fact", "computed_relation", "hypothesis"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str

    @computed_field
    @property
    def visual_style(self) -> Literal["solid", "dashed", "dotted"]:
        return {"fact": "solid", "computed_relation": "dashed", "hypothesis": "dotted"}[self.claim_type]
```

`PaperAtlasArtifact` must include schema version, dossier ID, focal paper ID, nodes, edges,
clusters, taxonomy, layouts, novelty deltas, unresolved gaps, opportunity hypotheses,
experiment paths, evidence coverage, and build/review receipts.

- [ ] **Step 4: Add idempotent persistence and schema indexes**

The migration creates `paper_atlases`, `paper_nodes`, `paper_edges`, and
`paper_atlas_versions`. Primary identifiers are stable text IDs; `(atlas_id, source_id,
target_id, relation, discovery_method)` is unique. JSON payload hashes prevent duplicate
versions. Repository writes are transactional and reject dangling endpoints.

- [ ] **Step 5: Verify SQLite/PostgreSQL repository conformance and commit**

```bash
python3 -m pytest tests/paper_atlas/test_models.py tests/paper_atlas/test_repository.py -v
git add pyproject.toml src/getinfo/paper_atlas src/getinfo/storage/migrations/0004_paper_atlas.sql tests/paper_atlas
git commit -m "feat: add evidence-backed paper atlas domain"
```

---

### Task 2: Resolve Paper Identity, References, and Historical Lineage

**Files:**
- Create: `src/getinfo/paper_atlas/resolver.py`
- Create: `src/getinfo/paper_atlas/lineage.py`
- Create: `tests/paper_atlas/test_resolver.py`
- Create: `tests/paper_atlas/test_lineage.py`
- Create: `tests/fixtures/paper_atlas/identity_sources.json`
- Create: `tests/fixtures/paper_atlas/reference_graph.json`

**Interfaces:**
- Produces: `PaperIdentityResolver.resolve(records) -> CanonicalPaperIdentity`.
- Produces: `LineageBuilder.build(focal_paper_id, records, evidence) -> LineageResult`.

- [ ] **Step 1: Write duplicate and temporal-direction tests**

```python
def test_arxiv_doi_and_openalex_records_resolve_to_one_paper(resolver, identity_fixture) -> None:
    result = resolver.resolve(identity_fixture)
    assert len(result.canonical_papers) == 1
    assert result.canonical_papers[0].external_ids == {
        "arxiv": "2401.01234", "doi": "10.1000/example", "openalex": "W123"
    }

def test_descendant_cannot_become_unmarked_ancestor(lineage_builder, graph_fixture) -> None:
    lineage = lineage_builder.build("paper-focus", graph_fixture, graph_fixture.evidence)
    assert "paper-later" not in lineage.ancestor_ids
```

- [ ] **Step 2: Implement conservative canonical resolution**

Resolution priority is DOI, arXiv ID/version family, OpenReview forum ID, exact normalized title
plus author/year agreement, then AI-assisted ambiguity review. A fuzzy title match alone may
create a candidate alias but cannot merge records.

- [ ] **Step 3: Build explicit ancestry and descendant paths**

Use publication time, references, method dependencies, author statements, and follow-up evidence.
Cycles remain visible as `conflicting_lineage` findings and are never silently broken. Store the
shortest evidence-backed explanation path from every visible ancestor or descendant to the focal
paper.

- [ ] **Step 4: Run tests and commit**

```bash
python3 -m pytest tests/paper_atlas/test_resolver.py tests/paper_atlas/test_lineage.py -v
git add src/getinfo/paper_atlas/resolver.py src/getinfo/paper_atlas/lineage.py tests/paper_atlas tests/fixtures/paper_atlas
git commit -m "feat: resolve paper identities and lineage"
```

---

### Task 3: Mine Computed Relations, Method Structure, and Novelty Deltas

**Files:**
- Create: `src/getinfo/paper_atlas/relations.py`
- Create: `src/getinfo/paper_atlas/opportunities.py`
- Create: `src/getinfo/paper_atlas/method_anatomy.py`
- Create: `tests/paper_atlas/test_relations.py`
- Create: `tests/paper_atlas/test_novelty_delta.py`

**Interfaces:**
- Produces: `RelationMiner.mine(corpus, focal_id) -> RelationMiningResult`.
- Produces: `NoveltyAnalyzer.compare(focal_id, neighbor_ids, chunks) -> NoveltyDelta`.
- Consumes: an injected `SemanticSimilarityPort`; it does not require a specific embedding vendor.

- [ ] **Step 1: Write deterministic relation tests**

```python
def test_bibliographic_coupling_uses_shared_reference_ratio(miner) -> None:
    result = miner.bibliographic_coupling({"a": {"r1", "r2"}, "b": {"r2", "r3"}})
    assert result[("a", "b")].score == pytest.approx(1 / 3)
    assert result[("a", "b")].claim_type == "computed_relation"

def test_ai_opportunity_cannot_be_promoted_without_falsifier(analyzer) -> None:
    candidate = analyzer.normalize_opportunity({"hypothesis": "combine A and B"})
    assert candidate.status == "rejected"
    assert "missing_falsifier" in candidate.blockers
```

- [ ] **Step 2: Implement graph operators**

Implement Jaccard bibliographic coupling, co-citation counts normalized by citing-set size,
semantic-neighbor retrieval, shared author/lab links, dataset/benchmark overlap, method-component
dependency, contradiction, and replication relations. Algorithms return scores and evidence
receipts separately from display labels.

- [ ] **Step 3: Implement method anatomy and nearest-neighbor comparison**

Extract problem, assumptions, architecture, objective, data, training, inference, evaluation,
results, limitations, and failure modes into typed components. Compare the focal paper only with
resolved nearest neighbors and produce `introduced`, `modified`, `removed`, `combined`, and
`unproven` deltas with supporting chunks.

- [ ] **Step 4: Implement opportunity mining with explicit uncertainty**

Create candidates from contradictions, missing ablations, untested scale regimes, uncombined
method components, dataset gaps, benchmark saturation, failed replications, and cross-field method
transfer. Every opportunity requires a falsifiable statement, minimum experiment, expected
observation, disconfirming observation, and evidence IDs.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/paper_atlas/test_relations.py tests/paper_atlas/test_novelty_delta.py -v
git add src/getinfo/paper_atlas/relations.py src/getinfo/paper_atlas/opportunities.py src/getinfo/paper_atlas/method_anatomy.py tests/paper_atlas
git commit -m "feat: mine paper relations and novelty deltas"
```

---

### Task 4: Add the Single-Model Paper Research Workflow

**Files:**
- Create: `src/getinfo/paper_atlas/builder.py`
- Create: `src/getinfo/paper_atlas/contracts.py`
- Create: `config/paper-atlas-contracts.yaml`
- Create: `tests/paper_atlas/test_builder.py`
- Create: `tests/paper_atlas/test_single_model_route.py`

**Interfaces:**
- Produces: `PaperAtlasBuilder.build(dossier_id, focal_paper_id, policy) -> PaperAtlasBuildReceipt`.
- Consumes: `ResearchBlackboard`, `InvestigationLoop`, `ModelRegistry`, document chunks, graph operators, and repository.

- [ ] **Step 1: Write a failing one-model orchestration test**

```python
def test_one_capable_model_executes_all_cognitive_operations(builder, one_model_registry) -> None:
    receipt = builder.build("dossier-1", "paper-focus", PaperAtlasPolicy.fixture())
    assert receipt.status == "completed_validated"
    assert set(receipt.completed_operations) >= {
        "paper_walkthrough", "nearest_neighbor_search", "lineage_critique",
        "novelty_analysis", "opportunity_analysis", "experiment_compilation",
    }
    assert {call.model_id for call in receipt.model_calls} == {"gpt-5.6-pro-fixture"}
```

- [ ] **Step 2: Define operation-specific contracts over one blackboard**

Contracts must request different research objects rather than stylistic roles. Each operation
receives the current context receipt and returns evidence IDs, claims, uncertainty, missing
evidence, and child-workflow requests. The orchestrator executes:

```text
walkthrough -> nearest neighbors -> ancestry -> competing routes -> missing evidence search
-> novelty delta -> skeptical critique -> re-search -> opportunities -> experiments -> synthesis
```

- [ ] **Step 3: Add convergence and interruption rules**

Stop when critical gaps are resolved and two consecutive rounds add no high-confidence edge,
novel claim, contradiction, or experiment-changing evidence. Continue sensing in a separate lane;
a `FrontierInterrupt` checkpoints the atlas build and rescores it without losing state.

- [ ] **Step 4: Reject fake diversity and unsupported completion**

Calling one model under several agent names does not count as independent corroboration. Provider
failure, malformed structured output, one-source repetition, or missing critical paper chunks must
produce a truthful blocker. A critic may request more research, but it may not lower the gate.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/paper_atlas/test_builder.py tests/paper_atlas/test_single_model_route.py -v
git add src/getinfo/paper_atlas/builder.py src/getinfo/paper_atlas/contracts.py config/paper-atlas-contracts.yaml tests/paper_atlas
git commit -m "feat: build paper atlases with one strong model"
```

---

### Task 5: Compile Accurate Visual Specifications and Portable Graphs

**Files:**
- Create: `src/getinfo/paper_atlas/visual_spec.py`
- Create: `src/getinfo/paper_atlas/svg_renderer.py`
- Create: `tests/paper_atlas/test_visual_spec.py`
- Create: `tests/paper_atlas/test_svg_renderer.py`
- Create: `tests/fixtures/paper_atlas/visual_atlas.json`

**Interfaces:**
- Produces: `compile_visual_spec(atlas, view, focus_id) -> PaperAtlasVisualSpec`.
- Produces: `render_svg(spec) -> RenderedAtlas` with SVG bytes and node/edge manifest.

- [ ] **Step 1: Write line-style and label-integrity tests**

```python
def test_visual_compiler_preserves_claim_type_styles(atlas) -> None:
    spec = compile_visual_spec(atlas, view="lineage", focus_id=atlas.focal_paper_id)
    styles = {edge.id: edge.stroke_style for edge in spec.edges}
    assert styles["explicit-citation"] == "solid"
    assert styles["semantic-neighbor"] == "dashed"
    assert styles["future-opportunity"] == "dotted"

def test_svg_manifest_matches_rendered_graph(atlas) -> None:
    rendered = render_svg(compile_visual_spec(atlas, "lineage", atlas.focal_paper_id))
    assert rendered.manifest.node_ids == {node.id for node in atlas.visible_nodes}
    assert rendered.manifest.edge_ids == {edge.id for edge in atlas.visible_edges}
```

- [ ] **Step 2: Implement view-specific projections**

Support `lineage`, `landscape`, `timeline`, `method_anatomy`, `comparison`, `people_labs`,
`experiment_path`, and `opportunity`. Every visual spec contains stable IDs, short labels, full
labels, evidence links, relation explanations, accessible descriptions, layout hints, and a
fallback tabular representation.

- [ ] **Step 3: Implement deterministic SVG rendering**

Use stable sorting and seeded layout inputs. Render factual labels as text nodes, never generated
pixels. Long labels wrap within measured bounds; invalid coordinates, orphan edges, overlapping
focus labels, or missing evidence links fail validation.

- [ ] **Step 4: Run tests and commit**

```bash
python3 -m pytest tests/paper_atlas/test_visual_spec.py tests/paper_atlas/test_svg_renderer.py -v
git add src/getinfo/paper_atlas/visual_spec.py src/getinfo/paper_atlas/svg_renderer.py tests/paper_atlas tests/fixtures/paper_atlas/visual_atlas.json
git commit -m "feat: compile deterministic paper atlas visuals"
```

---

### Task 6: Implement Multimodal Generation and Evaluator-Optimizer Review

**Files:**
- Create: `src/getinfo/multimodal/__init__.py`
- Create: `src/getinfo/multimodal/models.py`
- Create: `src/getinfo/multimodal/driver.py`
- Create: `src/getinfo/multimodal/review_loop.py`
- Create: `src/getinfo/multimodal/screenshot_review.py`
- Create: `src/getinfo/multimodal/provenance.py`
- Create: `config/artifact-review-policy.yaml`
- Create: `tests/multimodal/test_review_loop.py`
- Create: `tests/multimodal/test_generated_media_provenance.py`

**Interfaces:**
- Produces: `MediaModelDriver.generate()`, `MediaModelDriver.review()`.
- Produces: `ArtifactReviewLoop.run(candidate, policy, context) -> ArtifactReviewReceipt`.

- [ ] **Step 1: Write minimum-round, blocker, and capability tests**

```python
def test_formal_artifact_cannot_publish_after_first_draft(review_loop) -> None:
    receipt = review_loop.run(fixture_report(), ReviewPolicy(min_revision_rounds=2, max_rounds=5))
    assert receipt.revision_rounds >= 2
    assert receipt.status == "completed_validated"

def test_unresolved_critical_visual_issue_blocks_at_iteration_limit(review_loop) -> None:
    receipt = review_loop.run(always_clipped_graph(), ReviewPolicy(min_revision_rounds=2, max_rounds=5))
    assert receipt.status == "failed_quality_gate"
    assert "critical_label_clipping" in receipt.blockers
```

- [ ] **Step 2: Implement the review state machine**

```text
draft -> deterministic_check -> semantic_critic -> visual_critic -> revision_required
-> deterministic_check ... -> validated | failed_quality_gate | completed_with_gaps
```

Each revision must respond to explicit prior findings. A repeated byte-identical candidate does
not increment the completed revision count. The loop stops at the quality threshold, hard blocker,
budget limit, or maximum round and preserves every candidate hash and decision.

- [ ] **Step 3: Add report, graph, and generated-image rubrics**

Report criteria: evidence fidelity, mechanism depth, context completeness, novelty, experiment
specificity, falsifiability, readability, and unsupported compression. Graph criteria: manifest
parity, label correctness, edge semantics, overlap, density, hierarchy, accessibility, and
`why connected` availability. Generated-image criteria: prompt/spec fidelity, factual-text risk,
legibility, composition, artifact defects, and evidence-label compliance.

- [ ] **Step 4: Implement candidate generation without making it mandatory**

When image generation is available, request two to four candidates under the same visual intent,
store each as `generated_asset`, review contact sheets or individual images, and revise/select up
to the policy limit. When unavailable, queue the request and continue with deterministic SVG/HTML;
do not fabricate an image or mark generation complete.

- [ ] **Step 5: Run tests and commit**

```bash
python3 -m pytest tests/multimodal -v
git add src/getinfo/multimodal config/artifact-review-policy.yaml tests/multimodal
git commit -m "feat: add multimodal evaluator optimizer loop"
```

---

### Task 7: Expose Paper Atlas and Review History through API and WebUI

**Files:**
- Modify: `src/getinfo/api/routes/paper_atlas.py`
- Modify: `src/getinfo/api/routes/multimodal_review.py`
- Create: `tests/api/test_paper_atlas_api.py`
- Modify: `webui/src/pages/PaperAtlasPage.tsx`
- Modify: `webui/src/pages/MultimodalReviewPage.tsx`
- Create: `webui/src/components/paper-atlas/PaperAtlasCanvas.tsx`
- Create: `webui/src/components/paper-atlas/RelationEvidenceDrawer.tsx`
- Create: `webui/src/components/paper-atlas/ViewSelector.tsx`
- Create: `webui/src/components/review/ReviewHistory.tsx`
- Create: `webui/tests/PaperAtlasPage.test.tsx`
- Create: `webui/e2e/paper-atlas.spec.ts`

**Interfaces:**
- Produces: `/api/v1/dossiers/{dossier_id}/paper-atlas` and `/api/v1/reviews/{artifact_id}`.
- Consumes: versioned atlas JSON, visual specs, and review receipts; never reads the database directly from React.

- [ ] **Step 1: Write API and UI contract tests**

```python
def test_edge_explanation_returns_evidence_receipts(client, dossier_id) -> None:
    atlas = client.get(f"/api/v1/dossiers/{dossier_id}/paper-atlas").json()
    edge_id = atlas["views"]["lineage"]["edges"][0]["id"]
    explanation = client.get(f"/api/v1/dossiers/{dossier_id}/paper-atlas/edges/{edge_id}").json()
    assert explanation["evidence_ids"]
    assert explanation["claim_type"] in {"fact", "computed_relation", "hypothesis"}
```

- [ ] **Step 2: Implement focused-first interactive views**

Default to the focal paper and one-hop context. Provide filters for relationship type, confidence,
year, lab, method, benchmark, and claim type. Expanding the field is explicit. Selecting a node
opens the paper walkthrough; selecting an edge opens evidence, discovery method, confidence, and
the human-readable connection explanation.

- [ ] **Step 3: Add review-history inspection**

Show initial candidate, revision diffs, screenshots, critic findings, model/capability route,
rubric scores, blockers, rejected generated candidates, and publication decision. Do not expose
secret headers, browser credentials, or private full-text prompts.

- [ ] **Step 4: Run component, build, and responsive screenshot tests**

```bash
python3 -m pytest tests/api/test_paper_atlas_api.py -v
cd webui && npm run test -- PaperAtlasPage && npm run build
npx playwright test e2e/paper-atlas.spec.ts
```

Expected: desktop, half-width, and mobile screenshots contain a nonblank graph, no critical
overlap, readable focus labels, and a working evidence drawer.

- [ ] **Step 5: Commit**

```bash
git add src/getinfo/api/routes/paper_atlas.py src/getinfo/api/routes/multimodal_review.py tests/api/test_paper_atlas_api.py webui
git commit -m "feat: expose paper atlas and multimodal review"
```

---

### Task 8: Integrate Renderers, StudyOS, Zotero, and Golden Dossier Acceptance

**Files:**
- Modify: `src/getinfo/renderers/paper_atlas.py`
- Modify: `src/getinfo/renderers/multimodal.py`
- Create: `tests/renderers/test_paper_atlas_export.py`
- Modify: `src/getinfo/integrations/studyos.py`
- Modify: `src/getinfo/integrations/zotero.py`
- Modify: `src/getinfo/dossiers/golden_benchmark.py`
- Create: `tests/golden/test_paper_atlas_acceptance.py`
- Create: `docs/operations/paper-atlas-and-multimodal-review.md`

**Interfaces:**
- Produces portable atlas JSON, interactive HTML, SVG, PNG snapshot, Obsidian embed, and review receipt.
- Extends `GoldenDossierEvaluation` with atlas evidence coverage and formal/visual review status.

- [ ] **Step 1: Write renderer parity and evidence-coverage tests**

```python
def test_all_atlas_exports_share_the_same_graph_manifest(rendered_outputs) -> None:
    manifests = [output.graph_manifest for output in rendered_outputs]
    assert all(manifest == manifests[0] for manifest in manifests[1:])

def test_golden_paper_dossier_requires_reviewed_atlas(evaluation) -> None:
    assert evaluation.paper_atlas_evidence_coverage >= 0.95
    assert evaluation.formal_artifact_review_rounds >= 2
    assert evaluation.critical_visual_blocker_count == 0
```

- [ ] **Step 2: Export portable and Obsidian-readable artifacts**

StudyOS receives a canonical paper note, local SVG/PNG preview, atlas JSON, interactive HTML link,
Zotero citekey, experiment links, and frontmatter containing dossier, paper, evidence, version, and
privacy scope. Markdown exports include a text fallback for every graph.

- [ ] **Step 3: Run one live Paper Atlas through the complete review loop**

Run:

```bash
python3 scripts/run_golden_dossier.py \
  --case kernel_design_autoresearch \
  --mode live \
  --profile single_strong_model \
  --require-paper-atlas \
  --require-multimodal-review \
  --output artifacts/golden/
```

Expected: `completed_validated` with at least three independent source families, traceable graph
edges, novelty delta, experiment path, two revision rounds, reviewed screenshots, and no synthetic
fallback; otherwise an exact blocker receipt.

- [ ] **Step 4: Run the complete focused suite and commit**

```bash
python3 -m pytest tests/paper_atlas tests/multimodal tests/api/test_paper_atlas_api.py tests/renderers/test_paper_atlas_export.py tests/golden/test_paper_atlas_acceptance.py -v
git add src/getinfo/renderers src/getinfo/integrations src/getinfo/dossiers/golden_benchmark.py tests/renderers tests/golden docs/operations/paper-atlas-and-multimodal-review.md
git commit -m "feat: complete reviewed paper atlas workflow"
```

---

## Continuous Execution Rules

1. Execute Tasks 1-8 in order; every later task consumes the typed artifacts of earlier tasks.
2. Continue automatically after each focused test and reviewer gate passes.
3. Use the same dossier blackboard and evidence receipts across cognitive operations.
4. Do not claim multi-model corroboration when one model performed multiple operations.
5. Pause only for missing credentials/capabilities, paid compute, irreversible actions, the first Paper Atlas visual checkpoint, or a critical scientific ambiguity that cannot be resolved from sources.
6. Every task writes `artifacts/implementation/paper-atlas/task-<n>/receipt.json` with files, tests, model calls, blockers, and next task.
7. Do not defer failed graph or visual validation to the user; revise within the configured loop first.

## Plan Self-Review Checklist

- Every factual graph edge has evidence and every inferred edge remains visibly typed.
- The workflow operates with one strong model and does not require fake model diversity.
- Deterministic SVG/HTML remains functional without image-generation capability.
- Generated images are explanatory, reviewable, versioned, and never treated as evidence.
- First drafts cannot publish; review limits cannot be converted into false success.
- Paper Atlas, HTML, Markdown, Obsidian, and Dashboard share one graph manifest.
- The first user-facing checkpoint includes actual desktop, half-width, mobile, SVG/PNG, and StudyOS outputs rather than a prose-only claim.
