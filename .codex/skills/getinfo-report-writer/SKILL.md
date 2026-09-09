---
name: getinfo-report-writer
description: Use when rendering GetInformation Chinese Markdown or HTML reports from completed analysis artifacts and routed SignalEvents.
---

# GetInformation Report Writer

Before rendering, use `getinfo-analysis-first-writer` for the research contract and quality gate.

Rules:

- Render from completed `analysis_artifact` records, not raw titles or collector summaries.
- Keep the Chinese private reading layer analytical and source-backed.
- Do not show dashboard metadata in the main note: source type, score, status, fact tag, or candidate state.
- Put unready items in Watchlist/backlog instead of polishing shallow text.
- Mark X/forum/private items as commentary or private prior unless public evidence cross-validates them.
- Render lab strategy, paper lineage, reproduction plan, latent connections, and next exploration tasks when they exist.
- Keep original source links. Avoid long copyrighted quotations.
- For Obsidian private daily output, keep Chinese as the main layer and include collapsed English blocks.
