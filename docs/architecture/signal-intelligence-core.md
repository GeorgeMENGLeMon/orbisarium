# Signal Intelligence Core

This layer turns collected information into ranked intelligence signals.

## Flow

```text
normalized_events / sources / entities / edges
  -> candidate_items
  -> signal_scores
  -> signal_events
  -> reports with feedback commands
  -> user_feedback
```

## Runtime Rules

- `rapid_scan` and `x_timeline` run deterministic candidate building and rule scoring only.
- `source_discovery` may call Codex for lightweight reranking after deterministic scoring.
- Codex rerank may propose routes and risks, but cannot promote sources, people, or skills.
- `daily` reads scored candidates and should only surface high-value accepted or shortlisted items.
- New sources, people, and relationship edges always start as candidates.

## Scoring

The first ranker is intentionally explainable. It combines novelty, source trust, person weight,
graph signal, research value, learning value, actionability, cross-validation, and recency, then
subtracts a noise penalty from source failures and negative feedback.

The current implementation is the v1 linear baseline. The v2 direction is a multi-operator
statistical ranker that combines Bayesian confidence, Personalized PageRank, BM25/embedding
relevance, time decay, MMR diversity, and feedback learning. Keep both implementation paths
documented in `docs/architecture/scoring-algorithm-implementation.md`.

Thresholds:

- `>=80`: accepted, can become `signal_events`.
- `65-79`: shortlisted, reviewed by the 4-hour Codex curator.
- `45-64`: remains candidate.
- `<45`: rejected unless protected by P0/P1 priority.

## Feedback

Reports include copyable `scripts/record_feedback.py` commands. The first supported feedback types
are `useful`, `not_useful`, `track_person`, `track_topic`, `too_noisy`, `make_learning_path`,
`make_deep_dive`, and `ignore_source`.
