CREATE TABLE IF NOT EXISTS paper_atlas_task23_execution_records (
  id TEXT PRIMARY KEY,
  invocation_id TEXT NOT NULL,
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  source_atlas_version_id TEXT NOT NULL
    REFERENCES paper_atlas_versions(id) ON DELETE RESTRICT,
  output_kind TEXT NOT NULL,
  producer_kind TEXT NOT NULL,
  producer_version TEXT NOT NULL,
  request_sha256 TEXT NOT NULL,
  input_sha256 TEXT NOT NULL,
  code_identity_sha256 TEXT NOT NULL,
  status TEXT NOT NULL,
  record_json TEXT,
  record_sha256 TEXT,
  signature_sha256 TEXT,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  error_type TEXT,
  UNIQUE (invocation_id)
);

ALTER TABLE paper_atlas_task23_producer_receipts
  ADD COLUMN execution_record_id TEXT;

ALTER TABLE paper_atlas_task23_producer_receipts
  ADD COLUMN execution_record_sha256 TEXT;

ALTER TABLE paper_atlas_task23_producer_receipts
  ADD COLUMN canonical_source_root_sha256 TEXT;

CREATE INDEX IF NOT EXISTS idx_paper_atlas_task23_execution_scope
  ON paper_atlas_task23_execution_records(
    atlas_id, source_atlas_version_id, output_kind, status
  );

CREATE INDEX IF NOT EXISTS idx_paper_atlas_task23_receipt_execution
  ON paper_atlas_task23_producer_receipts(execution_record_id);
