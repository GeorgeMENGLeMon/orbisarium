# AI Daily Brief Layout

## Product Decision

The AI Daily Brief should be a high-density intelligence page. It is not a magazine essay and not
a minimal news ticker. It should help George scan quickly, understand why each signal matters, and
decide what to do next.

Default choices:

- Reading mode: high-density intelligence page.
- Organization: hybrid `Top Signals + Research Info / AI Info / Finance Info`.
- Actions: every item includes `read`, `track`, `deep_dive`, and `ignore`.
- Visual: generate one summary image for the top 3-5 items.

## Page Structure

```text
AI Daily Brief
  0. Title
  1. Summary Image
  2. Executive Brief
  3. Research Info
  4. AI Info
  5. Finance Info
  6. Learning / Action Queue
  7. Watchlist
  8. Source Index
  9. Feedback Actions
```

## Sections

### 0. Title

Purpose: orient the day.

Fields:

- date and timezone
- run id
- source coverage count
- high-confidence signal count
- X-only commentary count
- failed sources count when available

### 1. Summary Image

Purpose: give a one-glance visual summary.

Rules:

- Use `hand_drawn_cartoon_infographic` by default.
- Store as `generated_asset`.
- The image explains the report; it is not evidence.

### 2. Executive Brief

Purpose: one-screen scan.

Content:

- one-sentence judgment
- 3-5 top signals
- one risk or uncertainty
- one recommended learning/action thread

### 3. Research Info

Purpose: research papers, lab research, benchmarks, datasets, AI for Science, formal reasoning, and academic people updates.

Each item:

- title
- media asset
- type
- importance
- confidence
- source
- summary
- why it matters
- technical / research context
- what to track next
- actions: `read`, `track`, `deep_dive`, `ignore`

### 4. AI Info

Purpose: OpenAI, Anthropic, Google DeepMind, Meta AI, xAI, Mistral, GitHub projects, X high-signal discussion, agent/tooling updates.

Default groups:

- OpenAI
- Anthropic
- Google DeepMind
- X / other research teams
- GitHub projects

Each item uses the same analysis-card fields as Research Info.

### 5. Finance Info

Purpose: full-market coverage in a Seeking Alpha-like analytical style, ordered by AI relevance.

Market Dashboard:

- US indices
- China / HK
- Crypto
- Rates
- FX
- Commodities
- Semiconductors
- AI-related names

Each finance signal:

- market move
- catalyst
- analysis
- AI relevance
- risk
- what to watch
- source
- actions

### 6. Learning / Action Queue

Purpose: convert intelligence into study.

Content:

- 1-3 concepts to learn
- suggested source order
- possible hands-on task
- links to StudyOS target pages when available

### 7. Watchlist

Purpose: keep unresolved threads alive.

Content:

- items needing cross-validation
- people/sources to verify
- claims that need official confirmation
- promising topics for weekly curator
- items needing market validation

### 8. Source Index

Purpose: make the report auditable.

Rules:

- Include every source URL used in the report.
- Keep X-only or social-only signals visibly marked in the relevant card.

### 9. Feedback Actions

Purpose: make the system learn from reading.

Each item must expose:

```text
read
track
deep_dive
ignore
```

The first implementation may render these as copyable `scripts/record_feedback.py` commands. WebUI
buttons can replace the commands later.

## Top 3-5 Summary Image

Purpose: generate one image summarizing the most important 3-5 items.

Provider strategy:

```text
Vertex AI Gemini
```

Model preference:

```text
gemini-3.1-pro-preview
```

Note: `gemini-3.1-pro-preview` is the preferred model for the summary image planning path through
Vertex AI. The system should keep provider preflight checks because account access and API/runtime
support can differ between local CLI and VPS automation.

Style profile:

Default daily style is `hand_drawn_cartoon_infographic`, adapted from the OpenClaw report image
spec. Weekly and knowledge-base summaries should use `chalkboard_infographic`.

- Form: vertical 1200x1600 information graphic, not poster art or magazine cover.
- Aesthetic: hand-drawn cartoon infographic, light and approachable, but still high-density and technical.
- Language: title and labels can use English; descriptions use Chinese with English technical terms preserved.
- Typography: hand-drawn but clean sans-serif feel; Chinese text must remain readable, not scribbly.
- Structure: title bar, 3-5 core signal cards, Branch activity strip, KPI stats, 1-2 action prompts.
- Daily palette: warm white/cream background `#FFF8F0`, charcoal text `#2D2D2D`, blue `#3B82F6`, green `#10B981`, orange `#F97316`, light gray `#E5E5E5`.
- Weekly chalkboard palette: dark green `#2B4C3F`, chalk white `#F5F0E8`, chalk yellow `#FFD93D`, chalk blue `#7EC8E3`, chalk orange `#FF8C42`.
- Visual elements: hand-drawn cards, soft borders, simple doodle arrows, Branch dots/blocks, KPI number blocks, compact action strip.
- Avoid: vague stock-photo mood, futuristic city backgrounds, decorative bokeh, gradient orbs, unsupported claims, long URLs.
- Policy: private by default; public reuse requires human review.

Historical style variants from the OpenClaw spec:

- `hand_drawn_cartoon_infographic`: light, playful, high-density daily/WeChat default.
- `chalkboard_infographic`: weekly review / knowledge-base default with dark green chalkboard background.
- `signal_terminal_infographic`: dark Bloomberg Terminal / The Verge-like technical variant.
- `dense_technical_briefing_card`: stricter internal technical card variant, useful when image text accuracy is more important than expressiveness.

## Media Asset Rules

Every card should include a media asset when available.

Allowed asset types:

- `evidence_asset`: official cover image, YouTube thumbnail, X screenshot, GitHub screenshot.
- `enhanced_asset`: fidelity-preserving enhancement only; no factual redraw.
- `generated_asset`: AI-generated explanation or summary image; not factual evidence.

Media priority:

1. official `og:image` / `twitter:image`
2. YouTube `maxresdefault.jpg`
3. GitHub repo screenshot / OpenGraph card
4. X screenshot / X article screenshot
5. safe enhanced image
6. generated explanatory image

YouTube thumbnails should probe `maxresdefault` before falling back to `sddefault` or `hqdefault`.
Generative repair is human-triggered only.

Layout proportions for `signal_terminal_infographic`:

| Area | Height | Content |
| --- | ---: | --- |
| Title bar | 12% | `DAILY AI SIGNAL` + date |
| Core signals | 45% | 3-5 cards with title, source, key number, why it matters |
| Branch activity | 18% | active/silent Branch dots or blocks |
| KPI stats | 10% | signals, sources, active branches |
| Action prompts | 10% | 1-2 recommended actions |
| Padding | 5% | 48px horizontal, 40px vertical target |

Hard requirements:

- All text must be readable on a phone screen.
- Dates, names, numbers, and source labels must match the report exactly.
- Show exactly 3-5 core signals.
- Branch activity must distinguish active and silent branches.
- Do not include events or numbers not present in the structured input.

Suggested prompt skeleton:

```text
Create a high-density AI intelligence briefing card for {date}.
Audience: private technical research/workflow review.
Language: Chinese with key English technical terms preserved.
Layout: 3-5 compact signal blocks, each with title, type, why it matters, and source label.
Style: hand_drawn_cartoon_infographic; warm white background; hand-drawn but clean technical
infographic; Chinese body text with English technical terms; high density but readable; simple
doodle arrows and soft card borders; no decorative orbs; no stock-photo background; no vague
futuristic city imagery.
Content:
{top_3_to_5_structured_items}
```

## Acceptance Criteria

- Daily brief can be scanned in under 5 minutes.
- Every top item has source links and actions.
- X-only claims are visibly marked as commentary.
- The top 3-5 image prompt is generated from structured report data, not freeform memory.
- The image artifact is linked from `report_outputs` and stored as an `artifact`.
