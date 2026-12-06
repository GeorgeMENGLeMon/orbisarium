CREATE TABLE daily_editions_v2 (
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
  UNIQUE (run_id, product_id, manifest_sha256)
);

CREATE TABLE daily_edition_items_v2 (
  edition_id TEXT NOT NULL REFERENCES daily_editions_v2(id) ON DELETE CASCADE,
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

INSERT INTO daily_editions_v2 (
  id, run_id, edition_date, product_id, status,
  headline_count, dossier_count, archive_count, rejected_count,
  coverage_json, manifest_sha256, created_at
)
SELECT
  id, run_id, edition_date, product_id, status,
  headline_count, dossier_count, archive_count, rejected_count,
  coverage_json, manifest_sha256, created_at
FROM daily_editions;

INSERT INTO daily_edition_items_v2 (
  edition_id, normalized_event_id, record_key, primary_role,
  display_rank, route, source_id, reason, editorial_score,
  evidence_ids_json, item_json, created_at
)
SELECT
  edition_id, normalized_event_id, record_key, primary_role,
  display_rank, route, source_id, reason, editorial_score,
  evidence_ids_json, item_json, created_at
FROM daily_edition_items;

DROP TABLE daily_edition_items;
DROP TABLE daily_editions;

ALTER TABLE daily_editions_v2 RENAME TO daily_editions;
ALTER TABLE daily_edition_items_v2 RENAME TO daily_edition_items;

CREATE INDEX idx_daily_editions_date
  ON daily_editions(edition_date, product_id);
CREATE INDEX idx_daily_edition_items_role
  ON daily_edition_items(edition_id, primary_role, display_rank);
CREATE INDEX idx_daily_edition_items_record
  ON daily_edition_items(normalized_event_id);
