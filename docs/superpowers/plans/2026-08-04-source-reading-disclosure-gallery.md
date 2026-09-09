# Source Reading Disclosure Gallery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build one disposable HTML review artifact containing five switchable `原文精读` disclosure designs and a separate evidence-backed attachment section.

**Architecture:** A self-contained static HTML page owns its design tokens, semantic disclosure markup, style selector, local persistence, and restrained animation. Two copied sample images keep the preview portable; no production reader modules are touched.

**Tech Stack:** HTML5, CSS custom properties, native `<details>`, browser JavaScript, localStorage, Playwright visual QA.

## Global Constraints

- The artifact directory is `artifacts/temporary/reader-disclosure-gallery-2026-08-04/`.
- The production reader, report Markdown, evidence bundle, and renderer remain unchanged.
- `原文精读` is open by default.
- Exact quotes are limited to text already present in the verified sample dossier.
- Attachments remain outside the disclosure.
- No remote fonts, logos, gradients, generated charts, or decorative cards.
- Respect `prefers-reduced-motion` and preserve keyboard accessibility.
- Delete the entire temporary artifact directory only after the chosen design is integrated and verified in production.

---

### Task 1: Build the disposable disclosure gallery

**Files:**
- Create: `artifacts/temporary/reader-disclosure-gallery-2026-08-04/index.html`
- Copy: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/assets/lotr-title-screen.png` to `artifacts/temporary/reader-disclosure-gallery-2026-08-04/assets/lotr-title-screen.png`
- Copy: `output/reader-topic-first-preview/karpathy-opus5-lotr-world/assets/lotr-green-door-frame.png` to `artifacts/temporary/reader-disclosure-gallery-2026-08-04/assets/lotr-green-door-frame.png`

**Interfaces:**
- Consumes: the verified Karpathy dossier's canonical source URL, one evidence quote, translations, source figures, and public artifact links.
- Produces: a standalone page with `data-disclosure-style`, a five-option selector, semantic `details.source-reading`, and `section.related-artifacts`.

- [ ] **Step 1: Write the semantic report markup**

Create one real report slice with facts first, an open `原文精读` disclosure second, and `相关制品与附件` third. Keep X embed fallback content and the exact evidence quote inside the disclosure.

- [ ] **Step 2: Add the five tokenized visual systems**

Define one base disclosure layout and five selectors keyed by:

```css
html[data-disclosure-style="apple"]
html[data-disclosure-style="claude"]
html[data-disclosure-style="deepmind"]
html[data-disclosure-style="notion"]
html[data-disclosure-style="openai"]
```

Each selector changes form, indicator, typography, spacing, and motion timing without duplicating content markup.

- [ ] **Step 3: Add accessible switching and persistence**

Use `getinfo.reader.disclosure-gallery.v1` as the gallery-only storage key. On selection, update `document.documentElement.dataset.disclosureStyle`, selector state, and the visible style label. Restore `claude` when no valid saved state exists.

- [ ] **Step 4: Add restrained disclosure animation**

Keep native `<details>` semantics. Animate the content wrapper only when motion is allowed, cancel in-flight animation before reversing direction, and update status text after the state settles.

### Task 2: Verify the gallery before review

**Files:**
- Verify: `artifacts/temporary/reader-disclosure-gallery-2026-08-04/index.html`
- Create: `artifacts/temporary/reader-disclosure-gallery-2026-08-04/qa/desktop-claude.png`
- Create: `artifacts/temporary/reader-disclosure-gallery-2026-08-04/qa/mobile-notion.png`

**Interfaces:**
- Consumes: Task 1's static page.
- Produces: browser evidence that all five styles switch, disclosure semantics work, and desktop/mobile layouts remain readable.

- [ ] **Step 1: Validate static structure**

Open the page over the existing local HTTP server and assert that the selector has five options, `details.source-reading` starts open, the X embed is inside it, and `.related-artifacts` follows it.

- [ ] **Step 2: Exercise all five styles**

Switch `apple`, `claude`, `deepmind`, `notion`, and `openai`; confirm the root dataset and computed disclosure tokens change for every option.

- [ ] **Step 3: Exercise disclosure behavior**

Close and reopen the disclosure using its summary. Confirm `details.open`, status text, and content visibility agree after each animation.

- [ ] **Step 4: Capture desktop and mobile review images**

Capture 1440x1000 in Claude style and 390x844 in Notion style. Assert `document.documentElement.scrollWidth <= window.innerWidth` in both viewports.

- [ ] **Step 5: Present the local preview for user review**

Open the artifact URL in the in-app browser. Do not change production files or delete the temporary directory until the user selects or revises a design.
