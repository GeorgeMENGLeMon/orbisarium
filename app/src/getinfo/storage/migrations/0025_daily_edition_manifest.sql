CREATE TABLE IF NOT EXISTS daily_editions (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  edition_date TEXT NOT NULL,
  product_id TEXT NOT NULL,
  status TEXT NOT NULL,
  headline_count INTEGER NOT NULL,
  dossier_count INTEGER NOT NULL,
  archive_count INTEGER NOT NULL,
  rejected_count INTEGER NOT NULL,
  coverage_json TEXT NOT NULL,
  manifest_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (run_id, product_id)
);

CREATE TABLE IF NOT EXISTS daily_edition_items (
  edition_id TEXT NOT NULL REFERENCES daily_editions(id) ON DELETE CASCADE,
  normalized_event_id TEXT NOT NULL,
  record_key TEXT NOT NULL,
  primary_role TEXT NOT NULL,
  display_rank INTEGER,
  route TEXT NOT NULL,
  source_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  editorial_score REAL NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  item_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (edition_id, normalized_event_id),
  CHECK (primary_role IN ('headline', 'dossier', 'archive', 'rejected'))
);

CREATE INDEX IF NOT EXISTS idx_daily_editions_date
  ON daily_editions(edition_date, product_id);
CREATE INDEX IF NOT EXISTS idx_daily_edition_items_role
  ON daily_edition_items(edition_id, primary_role, display_rank);
CREATE INDEX IF NOT EXISTS idx_daily_edition_items_record
  ON daily_edition_items(normalized_event_id);
