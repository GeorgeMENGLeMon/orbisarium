CREATE TABLE IF NOT EXISTS paper_atlas_task23_producer_receipts (
  id TEXT PRIMARY KEY,
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  output_kind TEXT NOT NULL,
  canonical_payload_sha256 TEXT NOT NULL,
  receipt_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  signature_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (atlas_id, output_kind, canonical_payload_sha256)
);

ALTER TABLE paper_atlas_analysis_outputs
  ADD COLUMN producer_receipt_id TEXT;

CREATE INDEX IF NOT EXISTS idx_paper_atlas_task23_receipts_scope
  ON paper_atlas_task23_producer_receipts(atlas_id, output_kind);
