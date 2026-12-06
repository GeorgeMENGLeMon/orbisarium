CREATE TABLE IF NOT EXISTS paper_atlas_analysis_outputs (
  id TEXT PRIMARY KEY,
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  source_atlas_version_id TEXT
    REFERENCES paper_atlas_versions(id) ON DELETE RESTRICT,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  focal_paper_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  output_kind TEXT NOT NULL,
  status TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  authority_issuer_id TEXT NOT NULL,
  authority_attestation_sha256 TEXT NOT NULL,
  identity_authority_receipt_sha256 TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (atlas_id, output_kind, payload_sha256)
);

CREATE INDEX IF NOT EXISTS idx_paper_atlas_outputs_focal
  ON paper_atlas_analysis_outputs(
    dossier_id, focal_paper_id, output_kind, created_at
  );
