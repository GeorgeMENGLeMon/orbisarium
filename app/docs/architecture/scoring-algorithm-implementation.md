# Scoring Algorithm Implementation

This document records the two scoring implementations for GetInformation:

1. the current explainable linear baseline
2. the planned multi-operator statistical ranking system

## V1: Explainable Linear Baseline

V1 is implemented now under `src/getinfo/ranking/`.

Flow:

```text
candidate_items
  -> extract_features()
  -> score_candidates()
  -> signal_scores
  -> signal_events when score >= 80
```

Formula:

```text
score(c) = clamp(100 * sum(w_i * f_i(c)) - noise_penalty(c), 0, 100)
```

Current features:

| Feature | Weight | Implementation |
| --- | ---: | --- |
| `novelty` | 0.12 | `1 / sqrt(evidence_count)` |
| `source_trust` | 0.16 | source type base score plus status adjustment |
| `person_weight` | 0.12 | P0/P1 priority and person trust score |
| `graph_signal` | 0.14 | current edge/entity count proxy |
| `research_value` | 0.14 | research/code keyword matches and candidate type |
| `learning_value` | 0.12 | user-interest keyword matches |
| `actionability` | 0.08 | code/tool/tutorial/API keyword matches |
| `cross_validation` | 0.08 | distinct source count for the same fingerprint |
| `recency` | 0.04 | currently fixed at `1.0` |

Thresholds:

```text
>= 80   accepted -> write signal_events
65-79   shortlisted -> 4h Codex rerank review
45-64   candidate -> wait for more evidence
< 45    rejected unless P0/P1 protected
```

Implementation notes:

- Keep V1 as the cold-start fallback because it is deterministic, cheap, and debuggable.
- Every score writes feature JSON and an explanation into `signal_scores`.
- `rapid_scan` and `x_timeline` must only use V1 deterministic ranking.
- `source_discovery` may run Codex rerank after V1 has narrowed the candidate set.

## V2: Multi-Operator Statistical Ranker

V2 should not replace V1 immediately. It should add stronger operators and produce an ensemble
score while preserving V1 as a fallback.

Target flow:

```text
candidate_items
  -> hard filters
  -> Bayesian source/person confidence
  -> text relevance
  -> Personalized PageRank
  -> freshness/time decay
  -> multiplicative confidence gates
  -> ensemble mixer
  -> MMR report selection
  -> feedback learning
```

Target formula:

```text
base =
  0.35 * personal_relevance
+ 0.25 * graph_authority
+ 0.20 * research_value
+ 0.20 * actionability

confidence_gate =
  source_confidence
* cross_validation_confidence
* collector_reliability
* safety_confidence

time_gate = exp(-lambda * age_hours)

final_score =
  clamp(100 * base * confidence_gate * time_gate
        + feedback_bonus
        - noise_penalty,
        0,
        100)
```

### Operator 1: Bayesian Confidence

Use this for source, person, collector, and template quality.

Formula:

```text
confidence = (positive + alpha) / (positive + negative + alpha + beta)
```

Default:

```text
alpha = 2
beta = 2
```

Inputs:

- `useful`, `make_deep_dive`, `make_learning_path` count as positive feedback.
- `not_useful`, `too_noisy`, `ignore_source` count as negative feedback.
- collector success/failure can be converted into reliability evidence.

Recommended module:

```text
src/getinfo/ranking/source_quality.py
```

### Operator 2: Wilson Lower Bound

Use this when ranking sources, people, topics, and templates by feedback quality.

Purpose:

- Avoid ranking a source with `1/1 useful` above a source with `90/100 useful`.
- Prefer reliable high-confidence lower bounds over raw averages.

Recommended use:

```text
source_leaderboard_score
person_leaderboard_score
topic_quality_score
report_template_quality_score
```

Recommended module:

```text
src/getinfo/ranking/confidence.py
```

### Operator 3: Personalized PageRank

Use this for people, labs, papers, projects, organizations, and topic graph authority.

Graph:

```text
entities + people + sources + publications + projects + labs
edges: quotes, replies, mentions, coauthor, works_at, cites, maintains, implements
```

Formula:

```text
r = alpha * M * r + (1 - alpha) * p
```

Defaults:

```text
alpha = 0.85
max_iter = 50
tol = 1e-8
```

Personalization seed `p` should come from:

- P0 people
- user-tracked topics
- `harness/USER.md`
- positive feedback targets

Recommended module:

```text
src/getinfo/ranking/graph_rank.py
```

### Operator 4: Text Relevance

Use this to judge whether an item matches the user's actual interests.

V2.1 implementation:

```text
SQLite FTS5 or Postgres full-text
BM25(user_profile_query, candidate_text)
```

V2.2 implementation:

```text
embedding_similarity = cosine(embedding(user_profile), embedding(candidate_text))
personal_relevance = 0.5 * bm25 + 0.5 * embedding_similarity
```

Recommended module:

```text
src/getinfo/ranking/text_relevance.py
```

### Operator 5: Freshness / Time Decay

Use exponential decay for fast-moving news and slower decay for papers/lab pages.

Formula:

```text
freshness = exp(-lambda * age_hours)
lambda = ln(2) / half_life_hours
```

Defaults:

| Content type | Half-life |
| --- | ---: |
| X / social pulse | 12h |
| official announcements | 48h |
| papers / repos | 14d |
| lab / admissions / evergreen learning | 90d |

Recommended module:

```text
src/getinfo/ranking/freshness.py
```

### Operator 6: MMR Diversity Rerank

Use this for final report selection, not raw candidate scoring.

Formula:

```text
MMR(x) = lambda * relevance(x)
       - (1 - lambda) * max_similarity(x, selected)
```

Default:

```text
lambda = 0.72
```

Purpose:

- Avoid daily reports where all items are the same topic.
- Preserve high score while diversifying topic, source, person, and content type.

Recommended module:

```text
src/getinfo/ranking/diversity.py
```

### Operator 7: Feedback Learning

Use this after enough user feedback exists.

Early online update:

```text
useful -> small positive bonus for source/person/topic
too_noisy -> noise penalty for source/topic
track_person -> candidate tracking request
make_learning_path -> boost similar learning-value items
```

Later learned ranker:

```text
learned_score = P(useful | features)
final = 0.65 * operator_score + 0.25 * learned_score + 0.10 * codex_curator_score
```

Start with logistic regression; only move to LightGBM/LambdaMART after there are enough labels.

Recommended module:

```text
src/getinfo/ranking/learned_ranker.py
```

## Migration Plan

Implement V2 in this order:

1. `freshness.py`: replace fixed `recency = 1.0`.
2. `source_quality.py`: replace hard-coded source trust with Bayesian confidence plus source type prior.
3. `graph_rank.py`: replace edge-count `graph_signal` with Personalized PageRank.
4. `diversity.py`: apply MMR to report item selection.
5. `text_relevance.py`: add BM25, then embeddings later.
6. `learned_ranker.py`: train from `user_feedback` only after enough labels exist.

Keep `ALGORITHM_VERSION` explicit:

```text
signal-ranker-v1
signal-ranker-v2-operators
signal-ranker-v3-learned
```

Acceptance criteria:

- V1 and V2 scores can be compared side by side in `signal_scores`.
- V2 never promotes source/person/skill automatically.
- Every score remains inspectable with feature/operator JSON.
- `rapid_scan` stays cheap enough for 15-minute execution.
