CREATE TABLE IF NOT EXISTS source_interactions (
  id TEXT PRIMARY KEY,
  parent_normalized_event_id TEXT NOT NULL REFERENCES normalized_events(id) ON DELETE CASCADE,
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  interaction_type TEXT NOT NULL,
  external_id TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  author_entity_id TEXT REFERENCES entities(id) ON DELETE SET NULL,
  author_name TEXT NOT NULL,
  author_handle TEXT NOT NULL,
  author_url TEXT NOT NULL,
  text TEXT NOT NULL,
  published_at TEXT,
  value_score REAL NOT NULL,
  provenance_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  UNIQUE (platform, external_id),
  CHECK (interaction_type IN ('reply', 'quote', 'repost', 'comment'))
);

CREATE INDEX IF NOT EXISTS idx_source_interactions_parent
  ON source_interactions(parent_normalized_event_id, value_score DESC);
CREATE INDEX IF NOT EXISTS idx_source_interactions_author
  ON source_interactions(author_entity_id, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_interactions_url
  ON source_interactions(canonical_url);
