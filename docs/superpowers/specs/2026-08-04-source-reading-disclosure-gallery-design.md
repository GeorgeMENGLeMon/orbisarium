# Source Reading Disclosure Gallery Design

## Objective

Create one disposable HTML review artifact that lets the reader switch the same
`原文精读` disclosure among five visual languages. The gallery is a design review
surface only: it must not alter the production Research Reader, its Markdown,
evidence records, or report renderer.

The review artifact lives in:

`artifacts/temporary/reader-disclosure-gallery-2026-08-04/`

After the selected design is implemented and verified in the production reader,
that entire directory must be deleted.

## Content Boundary

The single disclosure is titled `原文精读` and is open by default. It contains:

1. The canonical X post embed with a direct-source fallback link.
2. Every exact source sentence available in the verified dossier evidence bundle.
3. Chinese translation, context, and English-reading notes for each exact sentence.
4. Compact source metadata and an explicit evidence boundary.

The disclosure does not contain source figures, video, runnable artifacts, source
code, comments, research interpretation, or conclusions. Those items appear in a
separate visible `相关制品与附件` section directly below the disclosure.

The current sample has one exact sentence in its verified evidence bundle. The X
embed represents the complete canonical post; the gallery must not reconstruct
additional verbatim source text from summaries.

## Design Research

- Apple disclosure controls establish a direct relationship between a descriptive
  label and the content it reveals, with a directional indicator that changes state:
  <https://developer.apple.com/design/human-interface-guidelines/disclosure-controls>
- Anthropic describes Claude as a clear, calm space for sustained thought:
  <https://www.anthropic.com/news/claude-is-a-space-to-think>
- Google Material motion uses movement to preserve origin, continuity, and focus
  when content expands:
  <https://design.google/library/making-motion-meaningful>
- Notion's page redesign uses standardized spacing and neighboring-block rules to
  preserve document rhythm:
  <https://www.notion.com/blog/updating-the-design-of-notion-pages>
- OpenAI's design guidelines combine geometric precision with approachable,
  humanistic typography:
  <https://openai.com/brand/>
- Typora treats each reading theme as portable CSS and supports system light/dark
  behavior without changing Markdown content:
  <https://support.typora.io/About-Themes/>

These are transferable interaction and typography principles, not pixel copies.
The gallery uses no logos, proprietary fonts, or remote brand assets.

## Five Disclosure Styles

| ID | Label | Structure | Indicator | Motion | Typography |
| --- | --- | --- | --- | --- | --- |
| `apple` | Apple Disclosure | Translucent neutral surface with a hairline edge | Rotating chevron | 220ms ease-out height and opacity | macOS system sans |
| `claude` | Claude Editorial Fold | Warm paper with a restrained coral rule | Plus to minus | 260ms soft reveal with 4px lift | Charter-style heading, humanist body |
| `deepmind` | DeepMind Research Rail | Crisp research rail with a blue state line | Rotating segmented mark | 240ms emphasized continuity | precise system sans |
| `notion` | Notion Document Toggle | Unboxed indented document block | Small disclosure triangle | 160ms compact reveal | document-first system sans |
| `openai` | OpenAI Research Index | Monochrome rules and indexed metadata | Plus to minus | 210ms precise reveal | geometric system sans |

`claude` is the initial selection. The chosen style persists in local storage for
the gallery only and is independent of the production reader appearance key.

## Interaction Contract

- A compact top-right selector switches all disclosure design tokens immediately.
- The disclosure is a semantic `<details>` / `<summary>` pair and starts open.
- Mouse, touch, Enter, and Space preserve native disclosure behavior.
- The disclosure animation preserves a continuous content origin and never changes
  the order of source evidence.
- `prefers-reduced-motion: reduce` disables reveal and indicator animations.
- The expanded/collapsed status text updates without adding design commentary to
  the report content.
- The page works at 1440x1000 and 390x844 without horizontal overflow.

## Attachment Contract

The visible attachment section contains only evidence-backed items from the sample:

- The runnable 92-second Three.js artifact.
- The verified title-screen capture.
- The verified Hobbiton capture.
- Public source entry points and the author's relevant follow-up links.

Each item displays its type, provenance link, and evidential boundary. The section
does not invent a data chart or video file when one is not available.

## Acceptance

- One HTML page contains all five switchable styles.
- The `原文精读` disclosure is open on first load and can be closed and reopened.
- The canonical X post and verified close reading remain inside the disclosure.
- Figures and runnable/source artifacts remain outside and below the disclosure.
- Style selection survives reload and does not write the production appearance key.
- All links remain usable when the X embed cannot load.
- Desktop and mobile screenshots show no clipped labels, overlap, or horizontal
  overflow.
- The artifact directory is recorded for deterministic deletion after production
  integration.

## Approved Production Integration

The review direction is approved with these production changes:

1. The canonical source embed and direct source link live outside the disclosure
   and appear before the event narrative. They remain useful even when no exact
   close-reading segments are available.
2. `原文精读` is a semantic disclosure, open by default. It contains only ordered
   source segments, Chinese translation, context, and language notes. Figures,
   video, code, source links, and evidence-boundary material remain outside it.
3. The five gallery designs become source-reading tokens inside the matching
   production reader themes: Apple, Claude, DeepMind, Notion, and OpenAI. The
   reader `Default` theme supplies a sixth restrained form.
4. The source-reading compiler consumes structured segment records instead of
   guessing boundaries from rendered Markdown. Every segment carries source URL,
   locator, evidence ID, role, original text, translation, and optional context or
   language notes.
5. Public sources remain subject to the short-quotation policy. A private capture
   may supply full-text reading only when its capture bundle explicitly records
   `private_full_text_reading=true`. Missing or incomplete coverage produces a
   visible coverage note and a repair request; it never triggers reconstruction
   from a title, summary, or model memory.
6. Once the production reader passes static, interaction, desktop, and narrow-panel
   checks, delete `artifacts/temporary/reader-disclosure-gallery-2026-08-04/` and
   stop its temporary local preview service.
