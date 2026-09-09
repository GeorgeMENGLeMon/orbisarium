# Reader Appearance Themes Design

## Objective

Add a display-only appearance layer to the standalone GetInformation Research Reader. The source Markdown, topic-first information architecture, evidence boundaries, collapsed dossiers, and print behavior remain unchanged. A reader can switch styles from an `Aa` control, tune a custom style, and reopen the local HTML with the same saved appearance.

This is an inspired reading system, not a pixel-for-pixel copy of another product. Proprietary fonts and remote assets are intentionally excluded so every report remains portable and works offline.

## Reference Research

### OpenAI

- Reference: <https://openai.com/research/>
- Article reference: <https://openai.com/index/economic-research-exchange/>
- Transferable traits: restrained black-and-white hierarchy, generous whitespace, large direct headings, minimal decoration, and strong separation between metadata and the main argument.
- Reader translation: a wider 820px measure, system sans typography, high contrast, one-pixel section rules, and near-monochrome navigation.

### Notion

- Design note: <https://www.notion.com/en-gb/blog/updating-the-design-of-notion-pages>
- Page styling controls: <https://www.notion.com/en-gb/help/customize-and-style-your-content>
- Notion describes standardized spacing, clearer paragraph breaks, compact adjacent list items, and block-neighbor rules as the basis of readable page rhythm.
- Browser measurement on the official design article: 54px sans H1; 700px, 20px/31px serif body text.
- Reader translation: 700px editorial-serif body, sans headings and controls, compact list rhythm, 13px paragraph spacing, and subdued gray structure.

### Readwise Reader

- Appearance documentation: <https://docs.readwise.io/reader/docs/faqs/appearance>
- Product overview: <https://readwise.io/read>
- Reader exposes an `Aa` control for typeface, font size, line spacing, and line width. Its documented font-size range begins at 14px, and long-form reading intentionally reduces action-heavy chrome.
- Reader translation: warm paper, 700px measure, 20px editorial serif, comfortable paragraph spacing, orange focus accent, and the same core appearance controls.

### Nature

- Article reference: <https://www.nature.com/articles/s42256-020-0144-y>
- Author structure guidance: <https://www.nature.com/nature/for-authors/initial-submission>
- Browser measurement on the article: 752px body width, 18px/32.4px Palatino-style body, serif headings, white paper, and strong publication metadata.
- Reader translation: 752px measure, 18px/1.8 journal serif, red section rule and link accent, square corners, and denser scientific hierarchy.

### Claude

- Product reference: <https://claude.com/>
- Design principle: <https://www.anthropic.com/news/claude-is-a-space-to-think>
- Anthropic describes Claude as a clear space to think and work. The official product and editorial surfaces use warm neutrals, restrained coral accents, generous whitespace, and a quieter hierarchy than a conventional dashboard.
- Reader translation: warm paper, a 740px reading measure, humanist-sans body text, editorial-serif headings, soft rules, coral links, and spacious section rhythm.

## Presets

| Preset | Body | Column | Size / line height | Paragraph gap | Primary visual behavior |
| --- | --- | ---: | ---: | ---: | --- |
| User Default | System sans | 790px | 16px / 1.72 | 18px | Existing balanced research layout; follows system dark mode |
| Claude | Humanist sans, serif headings | 740px | 18px / 1.75 | 21px | Warm, spacious, quietly editorial reading |
| OpenAI | System sans | 820px | 17px / 1.68 | 20px | Restrained, wide, high-contrast editorial layout |
| Notion | Editorial serif | 700px | 20px / 1.55 | 13px | Clear paragraph rhythm and compact lists |
| Readwise | Editorial serif | 700px | 20px / 1.62 | 22px | Warm, focused power-reader layout |
| Nature | Journal serif | 752px | 18px / 1.8 | 24px | Scientific publication hierarchy |
| Custom | User-selected | 620-920px | 14-24px / 1.4-2.0 | 10-28px | Saved local typography and colors |

## Architecture

`reader_appearance.py` owns:

1. Theme metadata and CSS custom-property bundles.
2. A pre-paint bootstrap that restores the selected theme before the stylesheet is parsed.
3. The accessible `Aa` trigger and appearance dialog.
4. The local interaction and persistence script.

`reader.py` consumes those four fragments. All content rendering remains in the existing generic and topic-first renderers.

The storage key is `getinfo.reader.appearance.v1`. It stores only the selected theme and custom display values. It never stores report content, evidence, source text, secrets, or private-feed data.

## Interaction Contract

- The production top bar exposes one flat horizontal theme strip. Its six
  one-click choices are `Default`, `Apple`, `Claude`, `DeepMind`, `Notion`, and
  `OpenAI`; no dropdown or second click is required for these choices.
- Hover and keyboard focus preview the control affordance and expose the full
  theme name, but a theme changes only on click, Enter, or Space so accidental
  pointer movement cannot rewrite the saved preference.
- A trailing ellipsis button opens the existing appearance panel for secondary
  presets (`Readwise`, `Nature`) and `Custom` typography/color controls.
- Every preset is a real button with synchronized selected state across the
  theme strip and overflow panel.
- `Escape`, outside click, the close button, and keyboard focus all behave predictably.
- Selecting a custom control immediately activates `Custom` and saves the bounded value.
- Custom palettes derive muted text, rules, soft accents, code contrast, and browser color scheme from the selected paper, ink, and accent colors, so light and dark combinations remain coherent.
- Reset removes the storage record and returns to User Default.
- The panel is at most `calc(100vh - 76px)` high and scrolls internally on small screens.
- Print hides the application bar, table of contents, and appearance panel; it expands the research dossiers and forces white paper with black text.
- On narrow reader panels the six-choice rail scrolls horizontally while the
  ellipsis remains reachable; labels never wrap or resize the top bar.

## Acceptance Evidence

- Static appearance and content-regression tests pass.
- All presets produce distinct computed font, width, color, and spacing values.
- Custom settings survive a browser reload and reset removes them.
- A dark custom palette switches to dark browser controls, keeps supporting colors legible, and introduces no horizontal overflow.
- 1440x1000 and 390x844 browser checks have no horizontal overflow.
- The 390px appearance panel remains fully inside the viewport.
- The updated 31-page PDF contains no appearance UI and preserves the expanded research content.
