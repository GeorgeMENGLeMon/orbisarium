# Summary Image Style Spec

This spec ports the useful parts of the OpenClaw `Report 总结图制图规范` into the Codex-only
GetInformation system.

## Default Style

Use `hand_drawn_cartoon_infographic` for the AI Daily Brief summary image. Use
`chalkboard_infographic` for weekly reviews and knowledge-base summaries.

Intent:

- replace the top TL;DR text with a high-density visual summary
- help the reader understand the day in 3 seconds
- improve readability and shareability while preserving factual precision

## Format

```text
size: 1200x1600
orientation: vertical
file_name: signal-daily-YYYY-MM-DD.png
storage: artifacts / report output images
```

## Layout

| Area | Content | Target |
| --- | --- | --- |
| Title | `DAILY AI SIGNAL` + date | large, clear, English title |
| Core signals | 3-5 most important signals | card/block per signal |
| Branch activity | active/silent Branch status | dots or color blocks |
| KPI stats | signals / sources / active branches | large numbers |
| Actions | 1-2 recommended actions | short Chinese action text |

## Visual System

Daily default palette: `hand_drawn_cartoon_infographic`

| Role | Hex | Use |
| --- | --- | --- |
| Background | `#FFF8F0` | warm paper-like background |
| Primary text | `#2D2D2D` | title and body |
| Secondary text | `#6B7280` | metadata and source labels |
| Accent blue | `#3B82F6` | core signal border, active Branch |
| Accent green | `#10B981` | positive KPI, growth |
| Accent orange | `#F97316` | action prompts, important highlights |
| Divider gray | `#E5E5E5` | separators and silent branches |

Weekly/default knowledge palette: `chalkboard_infographic`

| Role | Hex | Use |
| --- | --- | --- |
| Background | `#2B4C3F` | dark green chalkboard |
| Primary text | `#F5F0E8` | chalk-like title and body |
| Accent yellow | `#FFD93D` | key numbers and theme titles |
| Accent blue | `#7EC8E3` | Branch names and trend markers |
| Accent orange | `#FF8C42` | warnings and action prompts |

Typography:

- English and numbers: hand-drawn readable sans/mono style; keep alignment clean.
- Chinese: clean Noto Sans SC / PingFang SC-like sans serif, not overly scribbled.
- Keep font hierarchy to 4 levels: title, card title, body, metadata.
- Text must remain readable on phone screens.

Card rules:

- Core signal cards use rounded rectangles and a 4px colored left border.
- Each card includes source label, title, key number or claim, and one short reason.
- Do not place long URLs in the image; use concise source labels such as `[OpenAI]`, `[arXiv]`, `[Karpathy/X]`.

Branch activity:

- Use 12 dots or blocks when branch data exists.
- Active branches use accent color.
- Silent branches use gray at low opacity.

## Variants

| Variant | Description | Use |
| --- | --- | --- |
| `hand_drawn_cartoon_infographic` | warm white, playful hand-drawn infographic | default daily |
| `chalkboard_infographic` | dark green chalkboard, chalk-like text | weekly/knowledge-base summaries |
| `signal_terminal_infographic` | dark high-contrast terminal/editorial information graphic | optional technical variant |
| `dense_technical_briefing_card` | strict internal technical card | when text accuracy matters most |

## Prompt Skeleton

```text
Create a vertical 1200x1600 information graphic.
Style: hand_drawn_cartoon_infographic, warm paper-like background, playful but precise hand-drawn
technical infographic, high density, no decorative filler.
Language: title and labels in English, descriptions in Chinese with key English technical terms.
Typography: readable hand-drawn sans/mono feel for English and numbers, clean Chinese sans serif.

Title: DAILY AI SIGNAL · {date}

Core signals: exactly 3-5 cards.
For each card include source label, short title, key number or claim, and why it matters.

Branch activity: {branch_activity}
KPI stats: {signal_count} signals · {source_count} sources · {active_branch_count}/{branch_count} branches active
Actions: {actions}

Hard rules:
- Use only the provided facts and numbers.
- No unsupported events, no invented metrics.
- All text must be readable on a phone screen.
- No stock-photo background, no futuristic city, no bokeh, no gradient orbs.
```

## Quality Gate

Hard requirements:

- H1: all text readable on phone.
- H2: numbers, names, dates match report data exactly.
- H3: exactly 3-5 core signals.
- H4: Branch activity distinguishes active and silent branches.
- H5: report date is correct.
- H6: no hallucinated events or metrics.

Soft requirements:

- S1: consistent palette, typography, and layout across days.
- S2: enough information density to understand the day without reading the full report.
- S3: Chinese-English mixed technical phrasing.
- S4: visually balanced, no distracting decoration.
- S5: share preview remains recognizable.
