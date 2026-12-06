# GetInformation WebUI Design Lab

## Goal

Design a restrained HTML WebUI for the GetInformation VPS runtime that can later replace the current
read-only diagnostic page.

This round is preview-first:

- build multiple directions
- pressure-test them against a fixed reference pack
- keep the files readable for both humans and Codex
- preserve a path to eventual implementation in the existing Python WebUI

## Roles

Three design lanes are used:

1. `Codex-led`
2. `Claude-led`
3. `Gemini-led`

Each lane goes through five critique rounds. The same 15-site reference pack is reused in every
round so that comparisons remain stable.

## Five-Round Critique Structure

### Round 1 — Shell and Navigation

Check:

- sidebar width
- topbar utility density
- global information scent
- whether the product reads as an operator console instead of a SaaS marketing app

### Round 2 — Dashboard Density

Check:

- summary metrics
- report preview block
- quick status indicators
- whether the first screen supports a 20-second scan

### Round 3 — Investigative Surfaces

Check:

- logs
- traces
- source health
- candidate queue
- whether the UI supports diagnosis instead of only display

### Round 4 — Reading Experience

Check:

- daily brief rendering
- bilingual or mixed-language readability
- image placement
- action affordances such as `read`, `track`, `deep dive`, `ignore`

### Round 5 — Realism and Migration

Check:

- fit with the current Python web server
- implementation scope
- component reuse
- whether the preview can become the real UI without a rewrite from scratch

## Deliverables

Source previews live in:

- [docs/ui-previews/README.md](/Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/ui-previews/README.md)

The current preview set contains:

- a preview index
- a Codex-led direction
- a Claude-led direction
- a Gemini-led direction

Generated screenshots are written to:

- `artifacts/ui-previews/`

## Current Reality

- Codex local design work: available
- Gemini external review through Vertex wrapper: available
- Kiro Claude external review: available when prompted directly with compact context
- OpenAI API orchestration lane: configured locally but current bridge returned `401` during this design pass, so it is not treated as healthy for the external review loop

That means this round can run a real three-party process only in the sense of:

- Codex designs and synthesizes
- Claude critiques
- Gemini critiques

## Next Integration Step

After the preview direction is chosen, the implementation path should be:

1. promote the shell into the real Python WebUI
2. add report detail pages
3. add latest report preview
4. add run detail navigation with trace tail and structured summaries
5. add source and candidate queue views
