# Multi-Source Intelligence Strategy

Date: 2026-05-26

## Summary

The system should not be a generic feed reader. It should behave like a research assistant:

1. Watch high-trust official sources.
2. Watch high-signal people and communities.
3. Search deliberately for emerging topics.
4. Follow citations, replies, authors, labs, projects, and events into a candidate graph.
5. Collect full text only for top candidates.
6. Synthesize into daily reports, learning paths, lab surveys, and event/opportunity alerts.

The key design is a source pyramid:

```text
Tier 0: Official / primary evidence
Tier 1: Expert people and lab/project channels
Tier 2: High-signal communities and forums
Tier 3: Broad search / social / noisy discovery
```

Tier 0 and Tier 1 can support factual report claims. Tier 2 and Tier 3 are discovery/commentary
signals until cross-validated.

## Source Categories

### 1. Frontier AI Labs

Purpose:

- Product/research launches
- Technical reports
- Safety/system cards
- Developer platform updates
- Jobs, residencies, hackathons, grants, fellowships

Targets:

- OpenAI: news, research, developers, docs/changelog, cookbook, GitHub, YouTube.
- Anthropic: news, research, docs/release notes, cookbook/examples, GitHub.
- Google DeepMind: blog, research/publications, careers/students, YouTube.
- Google AI / Google Research: blog, publications, events, developer blogs.
- Meta AI: blog, research publications, GitHub, model releases.
- Microsoft Research / Azure AI: research blog, MSR publications, Azure AI updates.
- NVIDIA Research / Developer: research, blogs, CUDA/Triton/inference events.

Collection strategy:

- RSS/sitemap/news pages every 1-4 hours.
- Docs/changelog pages every 4-12 hours.
- GitHub org release watch every 1-4 hours.
- YouTube channel RSS daily.
- Event/careers/fellowship pages daily.

Report use:

- `AI Info` for company/tooling updates.
- `Research Info` for papers/technical reports.
- `Learning / Action Queue` for developer docs, tutorials, and new APIs.
- `Watchlist` for rumors or social-only claims until official page appears.

### 2. University Labs, Seminars, Courses, And Admissions

Purpose:

- Research direction tracking
- Faculty/student graph
- Seminars, reading groups, lab talks
- Course releases
- PhD/Master application intelligence

Targets:

- MIT CSAIL, MIT AI/ML, MIT EECS seminar pages.
- Stanford AI Lab, Stanford NLP, Stanford HAI, Stanford CS courses.
- CMU ML, CMU SCS, CMU LTI, CMU Robotics Institute.
- Berkeley BAIR, Berkeley Sky Computing, RISELab lineage.
- Princeton NLP, UW NLP, UIUC, Cornell, UCSD, UCLA, NYU, UT Austin.
- Oxford, Cambridge, EPFL, ETH, Tsinghua, Peking, Shanghai AI Lab, HKUST, NTU, NUS.

Collection strategy:

- Lab news/publications pages daily.
- Seminar/event calendars daily.
- Course pages weekly, with burst scans around semester starts.
- People pages monthly, plus on-demand after high-value paper detection.
- Publication pages and arXiv author searches daily/weekly.

Extraction:

- Lab name, institution, faculty, students/postdocs.
- Research topics, recent papers, code repos, datasets.
- Seminar title/speaker/time/link.
- Course syllabus, lecture videos, assignments, readings.
- Application/admission notes when public.

Report use:

- `Research Info` for papers and lab results.
- `Learning / Action Queue` for courses and reading groups.
- `Lab Survey` product for deeper school/lab investigation.
- `People Graph` for faculty/student/coauthor relations.

### 3. Papers, Code, Benchmarks, And Datasets

Purpose:

- Detect new research directions before they become products.
- Track reproducible code, benchmarks, and datasets.
- Connect papers to people/labs/projects.

Targets:

- arXiv: `cs.AI`, `cs.LG`, `cs.CL`, `cs.CV`, `cs.RO`, `cs.DC`, `cs.OS`, `stat.ML`, `q-fin`.
- Semantic Scholar and OpenAlex for citation/author metadata.
- Papers with Code for tasks, benchmarks, and code links.
- Hugging Face Papers, models, datasets, Spaces.
- GitHub trending/search/releases for implementation signals.

Collection strategy:

- arXiv category/query scan every 4 hours for key terms; daily broader scan.
- Semantic Scholar/OpenAlex enrichment for accepted paper candidates.
- GitHub repo watch every 1-4 hours for selected orgs/repos.
- Hugging Face trending/models/datasets daily, high-signal terms every 4 hours.

Search queries:

- `agent`, `tool use`, `computer use`, `code agent`, `reasoning`, `test-time compute`
- `inference`, `serving`, `KV cache`, `speculative decoding`, `Triton`, `CUDA`, `SGLang`, `vLLM`
- `world model`, `robotics`, `AI for science`, `formal theorem proving`
- `dataset`, `benchmark`, `eval`, `long context`, `memory`, `RAG`

Report use:

- `Research Info` for high-scoring papers.
- `AI Info / GitHub Projects` for repos and tools.
- `Learning Path` when a cluster repeats for multiple days.

### 4. X And Social Graph

Purpose:

- Early commentary
- People discovery
- Quote/reply/repost graph
- Links to blogs, papers, repos, and demos

Primary chain:

```text
local cache
-> RSSHub known timelines
-> FxEmbed/FxTwitter JSON
-> Brave site:x.com backfill
-> Readwise/shared mirror when available
-> manual review URL
```

Rules:

- X official API is not required for P0 because of cost.
- X-only content is `commentary_source`, not factual primary evidence.
- Replies, quotes, reposts, mentions, and coauthors create graph edges.
- Full report claims should prefer official paper/blog/repo links extracted from X.

### 5. Zhihu And Chinese Knowledge Communities

Purpose:

- Personalized learning source
- Chinese AI/MLSys/PhD/quant/career discussions
- Discovery of local high-signal authors and labs

Zhihu source modes:

- Official Zhihu API search/hotlist: discovery and summaries.
- Logged-in browser profile: private full-text capture for top candidates.
- Personal collections/follows/recommendations: interest priors, not public evidence.

Concrete Zhihu query families:

- AI Infra: `MLSys`, `vLLM`, `SGLang`, `Triton`, `CUDA`, `推理系统`, `KV Cache`, `FlashAttention`
- Research: `大模型 论文`, `世界模型`, `强化学习`, `具身智能`, `AI4Science`, `形式化证明`
- Study: `CS PhD`, `机器学习系统 实验室`, `CMU 课程`, `MIT 课程`, `Stanford CS`
- Finance/quant: `量化`, `金融大模型`, `K线大模型`, `对冲基金`, `CQF`
- Developer workflow: `Agent`, `Claude Code`, `Codex`, `MCP`, `RAG`, `工程化`

Schedule:

- Search API: every 1-4 hours with a rotating query budget.
- Hotlist: daily or 2-3 times/day depending quota.
- Personal collection/follow snapshot: daily.
- Full-text browser capture: top 20-60 candidates/day.

Report use:

- Private `Personal Feed Signals`.
- `Learning / Action Queue`.
- Candidate people/sources for graph expansion.

### 6. Forums And Developer Communities

Purpose:

- Practical engineering signals
- Tooling pain points
- Early library adoption
- Hidden gems and deep discussions that official blogs miss

Communities:

| Source | Best Access | Signal Type | Notes |
| --- | --- | --- | --- |
| Hacker News | Algolia API / Firebase API / RSS | launch discussion, engineering commentary | High value but noisy; use comment score and known domains. |
| LessWrong / Alignment Forum | RSS / site search / APIs if available | alignment, reasoning, agent theory | Good for conceptual research, lower for daily product news. |
| linux.do | Discourse JSON endpoints / RSS where available | Chinese developer discussion, AI tools | Treat as community signal; strong dedupe/noise filter. |
| V2EX | official/public API and RSS where available | Chinese dev trends | Useful for tool adoption and pain points, not primary evidence. |
| Stack Overflow / Stack Exchange | Stack Exchange API | concrete developer friction | Use tags and question velocity; not a news source. |
| GitHub Discussions / Issues | GitHub API | implementation pain, roadmap hints | Especially vLLM, SGLang, Triton, LangChain, LlamaIndex, OpenAI SDKs. |
| Hugging Face Forums/Discussions | forum/search/RSS where available | model/dataset/project issues | Good for model release and adoption tracking. |
| Reddit technical communities | official API/RSS/search, if compliant | broad community signal | Use sparingly; high noise. |

Ranking strategy:

- Start every forum item as `candidate`.
- Score by source trust, author history, links to primary sources, technical depth, engagement quality.
- Promote only when linked primary source, repeated discussion, or known expert involvement exists.
- Penalize repost farms, generic marketing, low-effort hot takes, and duplicate summaries.

### 7. Developer Platforms, Events, Hackathons, And Opportunities

Purpose:

- Catch useful events before they pass.
- Surface hackathons, grants, cloud credits, developer challenges, webinars, fellowships.
- Feed `Learning / Action Queue` and `Opportunities` output.

Targets:

- Google Cloud, Google Developers, Vertex AI, Google Research events.
- Cloudflare Developers, Workers AI, changelog, events.
- Microsoft Azure AI, Microsoft Reactor, Build/Ignite sessions.
- AWS ML/Bedrock, AWS events, workshops.
- NVIDIA Developer, GTC, CUDA/Triton/inference webinars.
- Hugging Face events, papers, model/dataset releases.
- GitHub Changelog, GitHub Universe/Satellite, Copilot developer updates.
- Vercel, Supabase, Modal, Replicate, LangChain, LlamaIndex, Weights & Biases.
- Kaggle competitions and datasets.
- University seminar calendars and conference deadlines.

Collection strategy:

- Changelog/blog RSS every 4-12 hours.
- Events pages daily.
- Conference/hackathon calendars daily.
- Deadline extraction with date parser.
- Push urgent items into `Opportunity Watch`.

Report use:

- Daily brief: only near-deadline or highly relevant events.
- Weekly report: event calendar and application/action plan.
- Learning path: workshops/courses tied to current focus.

## Concrete Query Strategy

The system should keep rotating query packs rather than doing one generic search.

### Research Query Pack

```text
("agent" OR "tool use" OR "computer use") AND (benchmark OR evaluation OR dataset)
("LLM inference" OR "serving" OR "KV cache" OR "speculative decoding")
("SGLang" OR "vLLM" OR "Triton" OR "CUDA kernel")
("world model" OR "robotics foundation model" OR "embodied AI")
("formal reasoning" OR "theorem proving" OR "proof assistant")
```

### Learning Query Pack

```text
("CS PhD" OR "machine learning systems lab" OR "MLSys lab")
("MIT course" OR "CMU course" OR "Stanford CS" OR "Berkeley CS")
("reading group" OR "seminar" OR "lecture notes") AI
```

### Developer Opportunity Query Pack

```text
("hackathon" OR "developer challenge" OR "grant" OR "credits") AI
("Vertex AI" OR "Workers AI" OR "Azure AI" OR "Bedrock") event
("webinar" OR "workshop" OR "bootcamp") ("agent" OR "LLM")
```

### Chinese Community Query Pack

```text
大模型 推理 系统
MLSys 实验室 申请
vLLM SGLang Triton CUDA
CS PhD 课程 讲义
量化 大模型 金融
```

## Output Mapping

| Signal | Output Product |
| --- | --- |
| top paper / lab result | Daily `Research Info`, weekly deep dive |
| tool/platform update | Daily `AI Info`, developer action queue |
| event/hackathon/grant | Daily urgent item, weekly opportunity calendar |
| strong forum discussion | Watchlist or community pulse unless primary source exists |
| recurring topic cluster | Learning path |
| new person/lab/project | Candidate graph update |
| private Zhihu collection/follow signal | Personal feed signals and learning queue |

## Implementation Priorities

### P0

- Dedicated browser profile collector for Zhihu and other logged-in private surfaces.
- Source registry entries for forums, developer events, labs, and papers.
- Query-pack based discovery runner.
- Candidate queue and ranking for all noisy community sources.

### P1

- Full forum collectors: HN, linux.do, V2EX, Stack Exchange, GitHub Discussions.
- Event/deadline extractor.
- Lab seminar and course page collector.
- People/lab/project graph expansion from papers and forum links.

### P2

- Web UI for source health, queued candidates, browser-login status, and feedback.
- Personalized topic model from user feedback and reading history.
- Learned ranker after enough feedback data exists.
