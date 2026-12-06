# Source Discovery and People Graph Cadence

## Summary

The system should imitate a careful human research habit: when it sees a strong post, paper, repo,
or lab update, it should follow the author, coauthors, maintainers, cited projects, labs, and quoted
experts into a candidate queue.

It should not immediately trust or activate every discovered source. Discovery creates candidates;
promotion requires evidence.

## Cadence

The system now uses three speeds:

- Radar loops: fast, cheap, deterministic collection and candidate queueing.
- Discovery loops: medium-frequency graph expansion and curator proposals.
- Synthesis loops: daily/weekly writing, learning paths, and public-safe drafts.

The fast loops should not call Codex for long-form writing. They should store raw evidence,
dedupe, update health, and queue candidate people/sources/edges. Codex becomes valuable after the
system has enough evidence to interpret, repair, and write.

| Loop | Frequency | Purpose | Examples |
| --- | --- | --- | --- |
| Rapid scan | 15m | Catch very fast-moving AI signals without LLM writing | P0/P1 X timelines, official lab deltas, arXiv/Papers with Code, GitHub releases |
| Hot timelines | 10m-30m | Catch fast-moving signals from P0/P1 people and sources | X timelines, official AI lab news, GitHub releases |
| Daily brief collection | daily | Build private AI daily brief and collect official updates | OpenAI, Google DeepMind, Anthropic, papers, tools |
| Source discovery | 4h | Follow good content into candidate people/sources/edges | blog authors, paper coauthors, repo maintainers |
| Weekly graph curator | weekly | Promote/degrade candidates, update watchlists, summarize graph changes | candidate people, lab pages, source health |
| Monthly lab survey | monthly or on demand | Deep investigation of universities, labs, faculty, admissions, and fit | MIT, CMU, Stanford, BAIR, DeepMind teams |

## High-Frequency Guardrails

- A 15-minute scan only creates raw events, normalized events, and candidate queue entries.
- Brave/X discoveries remain candidates and never become active sources directly.
- X-only facts are marked `commentary_source` until cross-validated.
- Long Codex synthesis runs stay daily/weekly/manual unless an urgent high-confidence trigger is added.
- Failed sources update `source_health` but must not block unrelated sources.
- Deduplication and cooldowns are required before adding more high-frequency sources.

## Discovery Targets

Configured in `config/discovery-policy.yaml`.

Initial target groups:

- Frontier AI labs: OpenAI, Google DeepMind, Anthropic, Meta AI, Microsoft Research.
- University AI labs: MIT CSAIL, CMU ML, Stanford AI Lab, Berkeley BAIR, Princeton NLP, UW NLP.
- Paper/code ecosystem: Papers with Code, arXiv, Semantic Scholar, OpenAlex, benchmark and dataset pages.
- Researcher graph: Andrej Karpathy, Lilian Weng, Simon Willison, Francois Chollet, Yann LeCun, Andrew Ng, and nearby high-signal researchers.
- Developer platforms and events: Google Cloud, Cloudflare Developers, Azure AI, AWS Bedrock, NVIDIA Developer, Hugging Face, GitHub, Vercel.
- Engineering communities: Hacker News, LessWrong, linux.do, V2EX, Stack Exchange, GitHub Discussions.
- Chinese knowledge communities: Zhihu plus selected engineering forums.

These are seed groups, not a closed list.

## Follow-the-Thread Behavior

When the system sees a good blog post:

1. extract author
2. discover author channels: X, blog, GitHub, Scholar, LinkedIn public page, homepage
3. extract mentioned people, projects, papers, and labs
4. queue candidates with evidence

When it sees a good paper:

1. extract authors and affiliations
2. extract lab/institution
3. find code repo, benchmark, dataset, project page
4. queue coauthors and lab sources

When it sees a good GitHub repo:

1. extract maintainers and org
2. detect related paper/project/site
3. watch releases if useful

When it sees a good X thread or quote:

1. extract author
2. extract quoted and mentioned people
3. preserve reply/quote/mention edges
4. keep X-only facts as `commentary_source`

When it sees a strong forum discussion:

1. extract primary-source links
2. extract high-signal authors and expert commenters
3. preserve topic/project/source candidate relations
4. keep the thread as community signal until a stronger source is attached

When it sees a relevant developer event or platform changelog:

1. extract date, deadline, registration page, and platform
2. rank by relevance to AI builders, research, and learning goals
3. route urgent items into `Opportunity Watch`
4. queue learning or application actions for the daily/weekly report

## Candidate Lifecycle

```text
candidate -> probation -> active -> degraded -> paused -> deprecated
```

Rules:

- New people and sources start as `candidate`.
- Brave/X discoveries never become active directly.
- Candidate person needs two high-trust signals or one strong non-X source.
- Candidate source needs successful fetch and relevance evidence before probation.
- Active promotion requires a promotion note.

## Why This Matters

This makes the system more like a research assistant than a feed reader. It notices not only the
content, but the social and institutional graph behind the content.
