---
name: getinfo-private-source-cleaner
description: Use when working with GetInformation private-source captures from Zhihu, X, browser profiles, Obsidian dropzone exports, or StudyOS notes where raw logged-in page text must be cleaned before analysis. Triggers include cleaning UI noise, preserving raw originals, generating clean.md, structuring prompt/code/JSON blocks, splitting high-value comments, embedding downloaded images, and deciding whether a private source item is worth deep research.
---

# GetInformation Private Source Cleaner

Use this skill immediately after a private collector produces raw browser text and before exporting to StudyOS or feeding deep research. The cleaner must preserve raw text and produce a structured clean reading layer.

## Required Chain

```text
raw browser capture
-> capture_bundle compile
-> clean private source capture v2.2
-> quality report
-> hard gate / review queue
-> StudyOS clean note
-> source_documents / document_chunks
-> candidate tasks / people graph
```

Do not export raw DOM text directly into StudyOS as the main reading note.

## Cleaning Contract

For each captured item:

1. Preserve the raw original in artifacts or `raw_json`.
2. Build a `capture_bundle` before choosing the reading layer:
   - include Web Clipper Markdown when present
   - include Playwright/browser raw text and raw markdown
   - include screenshots and media assets
   - include raw comments and parsed high-value comments
   - include author profile fields such as name, URL, headline, badges, and bio
   - score each source by structure quality, heading stability, code/table/link/image preservation, text length, and residual UI noise
   - select the highest-quality source as `cleaning.clean_markdown`, but keep every source in `cleaning.capture_bundle`
3. Generate a clean reading layer:
   - remove UI noise such as `赞同 / 收藏 / 喜欢 / 分享 / 收起`
   - remove repeated comment UI strings such as `理性发言，友善互动`
   - preserve meaningful author text, technical content, links, code, JSON, prompt templates, and diagrams
4. Detect structured blocks:
   - prompt templates -> fenced `markdown` or `text`
   - JSON definitions/workloads -> fenced `json`
   - Python/Bash/SQL/CUDA/Triton snippets -> fenced language block
   - YAML/TOML/config snippets -> fenced config block
   - directory trees -> fenced `text`
   - LaTeX/math expressions -> inline `$...$` or block `$$...$$`
   - paper lists/course lists/benchmark lists -> stable Markdown lists or tables when safe
   - URLs/arXiv/DOI/GitHub links -> explicit link/citation blocks
5. Respect heading boundaries:
   - use Obsidian Web Clipper / DOM Markdown headings as the structure oracle when available
   - do not create headings from bare words inside prose
   - especially do not split prose on `Definition`, `Workload`, `Baseline`, `Input`, or `Output` unless they are independent heading lines or present as headings in the oracle
   - slash commands, paths, metric names, and short equations such as `/humanize:gen-plan`, `docs/draft.md`, `speedup_factor`, `ratio_i = baseline_latency_i / candidate_latency_i`, and `avg_speedup = mean_i(ratio_i)` should be inline code
   - only multiline prompt templates, JSON, Python/CUDA snippets, shell sessions, and directory trees should become fenced code blocks
6. Split comments:
   - keep only information-dense comments
   - capture commenter name/url when available
   - render comments as `Comment N — 用户名`; if a URL is missing, mark `missing; needs profile expansion`
   - avoid treating the whole comment section as one comment
7. Embed media:
   - download images to StudyOS `assets/<source_document_id>/`
   - use Obsidian embeds: `![[assets/.../image-01.jpg]]`
8. Produce a quality report:
   - `content_value_score`
   - residual UI noise
   - prompt/code/math/table/link block detection
   - `structure_blocks` and `structure_block_counts`
   - `hard_check_failures`
   - whether human review or recrawl is needed

## Script

Run the bundled cleaner after collection:

```bash
python3 .codex/skills/getinfo-private-source-cleaner/scripts/clean_private_source_capture.py \
  --input artifacts/private-social-full-crawl/YYYY-MM-DD/zhihu-private-warmup.json \
  --output artifacts/private-social-full-crawl/YYYY-MM-DD/zhihu-private-warmup.cleaned.json \
  --quality-report artifacts/private-social-full-crawl/YYYY-MM-DD/zhihu-private-warmup.quality.json \
  --bundle-output artifacts/private-social-full-crawl/YYYY-MM-DD/zhihu-private-warmup.capture-bundles.json \
  --clipper-root /Users/mengqingliu/StudyOS/_Inbox/Dropzone
```

Then pass the cleaned JSON to StudyOS export and ingestion.

## Quality Rules

- A long article is not automatically useful.
- A short item can be useful if it contains a precise research/person/paper/repo/course clue.
- Private Zhihu/X evidence is a private prior until public sources verify it.
- Marketing, generic influencer content, and credential-only accounts should be rejected or downgraded.
- If residual UI noise, unfenced code, unformatted math, or comment-container text remains in a top item, route it to `review_queue` or recrawl before deep research.
- StudyOS export should use `cleaning.clean_markdown`; raw DOM text is only fallback/debug evidence.
- Deep research should prefer `cleaning.capture_bundle.selected_source_id` for reading, while retaining all bundle sources as provenance.

## Good Output

A clean note should read like:

````markdown
## Original

作者正文段落...

```json
{ "definition": "..." }
```

$$
O(n \log n)
$$

```markdown
# Kernel Design Agents Basic Flow Prompt
...
```

## High-Value Comments

### Comment 1 — Author / profile
...
````

Dashboard fields and quality diagnostics belong in frontmatter/debug appendices, not in the main reading body.
