# Private Source Web Clipper and Person Graph

## Purpose

Private logged-in sources such as Zhihu and X should not be treated as ordinary news feeds. They are personal interest sensors and graph-expansion triggers.

The system should capture:

- expanded original text
- question/article URL
- answer/article author
- author profile URL and identity clues
- high-value comments and commenters
- outbound links, projects, papers, courses, seminars, and named people
- follow-up tasks for public verification and multi-channel tracking

## Obsidian Web Clipper Policy

Obsidian Web Clipper can be useful as a manual capture tool, but the automated system should not depend on the browser extension being controllable.

The default implementation is a Web-Clipper-equivalent exporter:

```text
logged-in browser / CDP / Playwright
-> click expanded-original controls
-> extract original text, author, comments, links, images
-> write source_documents + document_chunks
-> write Obsidian Markdown into StudyOS dropzone
-> create person/channel/exploration candidates
```

StudyOS dropzone:

```text
/Users/mengqingliu/StudyOS/_Inbox/Dropzone/zhihu/YYYY-MM-DD/
```

Each note must include frontmatter:

- `platform`
- `privacy_scope`
- `source_url`
- `author_name`
- `author_url`
- `quality_score`
- `track_decision`
- `source_document_id`
- `feed_item_id`
- `publishable: false`

## Quality Filter

The system should not collect low-value influencer/marketing material simply because it appears in a feed.

Promote or track when there is evidence of:

- research, papers, datasets, benchmarks, code, reproducible experiments
- AI infrastructure, GPU/CUDA/kernel/compiler/systems content
- professional identity: lab, university, company research, PhD, professor, engineer with public work
- high-value comments by authors, researchers, builders, or practitioners
- mentions of seminars, courses, labs, repos, or named researchers

Reject or downgrade when there are signals of:

- marketing accounts
- generic "blogger" authority with no technical evidence
- self-promotion without code/paper/traceable work
- unverifiable identity claims
- broad emotional commentary with no research or build value

Short content is not automatically low value. A short answer can be high value if it contains a precise technical term, person, repo, paper, seminar, or experiment lead.

## Person Graph Expansion

For each high-value Zhihu/X author:

1. Create or update a `people` candidate.
2. Add the Zhihu/X channel to `person_channels`.
3. Queue `zhihu_author_channel_expansion` or equivalent:
   - personal homepage
   - GitHub
   - Google Scholar
   - LinkedIn
   - lab/company page
   - papers and talks
   - Bilibili/YouTube courses or seminars when relevant
4. Do not promote to active until public identity is verified.

For people mentioned in a high-value document, create `mentioned_person_or_org_expansion` tasks. Examples include named researchers, seminar communities, labs, and course networks.

## Trust Rules

- Zhihu/X private feed evidence is `private_personalized`.
- It can guide personal learning and discovery.
- It cannot become public factual evidence without public-source validation.
- Identity claims from profiles or comments are candidate evidence only.
- Official pages, Google Scholar, GitHub, lab pages, papers, and talks outrank profile bios and comments.

## Run Pattern

First pass:

```text
collect favorites/following/home recommendations
-> expand originals
-> keep high-value content
-> export to StudyOS dropzone
-> create graph/search tasks
```

Second pass:

```text
consume graph/search tasks
-> verify identities
-> find blogs/GitHub/Scholar/LinkedIn/lab pages
-> attach channels
-> create topic backfill and research invention tasks
```

Third pass:

```text
deep research
-> paper lineage
-> people/lab strategy
-> reproduction plan
-> experiment blueprint
-> private research note / daily brief
```
