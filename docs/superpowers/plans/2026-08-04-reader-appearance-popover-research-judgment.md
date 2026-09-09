# Compact Reader Appearance and Research Judgment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the permanent theme rail with an `Aa`-opened three-mode selector and strengthen the Karpathy research judgment.

**Architecture:** Keep appearance behavior in `reader_appearance.py` and content provenance in the dossier artifact. The Reader renderer only composes the existing fragments. Rebuild the real preview from the governed dossier after tests pass.

**Tech Stack:** Python HTML generation, CSS custom properties, vanilla JavaScript, pytest, Playwright CLI.

## Global Constraints

- The resting top bar shows only one accessible appearance icon.
- Primary labels are `Default`, `Essay`, `Focus`, and `...`.
- `Essay` maps to `claude`; `Focus` maps to `readwise`.
- Source text, evidence boundaries, report structure, and print output do not change.
- The commentary must not promote this Three.js artifact into a learned world-model result.

---

### Task 1: Lock the compact appearance contract

**Files:**
- Modify: `tests/test_reader_structure.py`

**Interfaces:**
- Consumes: `render_research_reader_html(product_id, title, markdown) -> str`
- Produces: regression assertions for trigger, primary choices, preset mappings, overflow membership, and accessibility state

- [ ] **Step 1: Write failing assertions**

Assert that the rendered HTML has `data-reader-appearance-toggle`, an initially
hidden `reader-primary-theme-popover`, exactly three primary theme buttons, and
mapping attributes `Essay -> claude` and `Focus -> readwise`. Assert that the
resting bar does not expose the old six-choice radiogroup.

- [ ] **Step 2: Verify the focused test fails**

Run: `pytest -q tests/test_reader_structure.py -k appearance`

Expected: failure because the current renderer exposes six permanent controls.

- [ ] **Step 3: Implement the compact trigger and popover**

Update `render_reader_appearance_trigger()` to render one `Aa` icon button and a
hidden primary popover. Keep the detailed panel renderer as the secondary surface.

- [ ] **Step 4: Implement synchronization and motion**

Update the appearance script to open/close the popover, synchronize selected
state, map the semantic modes to existing theme IDs, close on outside click and
Escape, and respect `prefers-reduced-motion`.

- [ ] **Step 5: Verify tests pass**

Run: `pytest -q tests/test_reader_structure.py -k appearance`

Expected: all selected tests pass.

### Task 2: Strengthen the governed research judgment

**Files:**
- Modify: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/karpathy-opus5-lotr-world.dossier.json`
- Modify: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/karpathy-opus5-lotr-world.dossier.yaml`
- Test: `tests/test_dossier_enrichment.py`

**Interfaces:**
- Consumes: `commentary_and_judgment_markdown` from the governed dossier
- Produces: source-bound commentary rendered by `render_dossier_event_markdown(...)`

- [ ] **Step 1: Add a failing content test**

Assert that the rendered commentary identifies program synthesis, artifact-level
evaluation, deterministic Three.js runtime, and the unsupported learned-world-model
claim.

- [ ] **Step 2: Verify the content test fails**

Run: `pytest -q tests/test_dossier_enrichment.py -k world_model`

Expected: failure because the current commentary lacks the complete distinction.

- [ ] **Step 3: Update governed JSON and YAML together**

Add concise paragraphs explaining mechanism, research object, world-model boundary,
and the multimodal verification bottleneck. Preserve all existing source URLs and
claim-strength wording.

- [ ] **Step 4: Verify the content test passes**

Run: `pytest -q tests/test_dossier_enrichment.py -k world_model`

Expected: pass.

### Task 3: Rebuild and visually verify the real reader

**Files:**
- Regenerate: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/karpathy-opus5-lotr-world.source.zh.md`
- Regenerate: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/karpathy-opus5-lotr-world.zh.html`
- Capture: `output/playwright/reader-theme-source-reading/compact-appearance-*.png`

**Interfaces:**
- Consumes: governed dossier plus production renderer
- Produces: the served 8765 preview and desktop/mobile QA evidence

- [ ] **Step 1: Regenerate through production functions**

Use `render_dossier_event_markdown`, `replace_numbered_event`, and
`render_research_reader_html`; do not hand-edit generated Markdown or HTML.

- [ ] **Step 2: Run focused regression tests**

Run: `pytest -q tests/test_reader_structure.py tests/test_dossier_enrichment.py tests/test_source_reading.py`

Expected: all tests pass.

- [ ] **Step 3: Exercise the live interaction at 1440px**

Verify the resting icon, animated primary popover, all three mappings, detailed
panel handoff, outside click, Escape, persistence, and source-reading disclosure.

- [ ] **Step 4: Exercise the live interaction at 390px**

Verify `document.documentElement.scrollWidth === window.innerWidth`, the popover
fits the viewport, and no label overlaps the overflow action.

- [ ] **Step 5: Keep the production preview available**

Confirm the 8765 URL returns HTTP 200 and close only the Playwright QA browser.

