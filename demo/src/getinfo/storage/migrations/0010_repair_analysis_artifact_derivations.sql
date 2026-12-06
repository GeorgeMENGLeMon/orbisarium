CREATE TABLE IF NOT EXISTS analysis_artifact_derivations (
  id TEXT PRIMARY KEY,
  source_artifact_id TEXT NOT NULL REFERENCES analysis_artifacts(id) ON DELETE RESTRICT,
  run_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  dossier_snapshot_id TEXT NOT NULL,
  dossier_snapshot_sha256 TEXT NOT NULL,
  derivation_type TEXT NOT NULL,
  base_artifact_sha256 TEXT NOT NULL,
  derived_artifact_sha256 TEXT NOT NULL,
  artifact_json TEXT NOT NULL,
  receipt_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(source_artifact_id, dossier_id, derivation_type, derived_artifact_sha256,
         dossier_snapshot_sha256)
);

CREATE INDEX IF NOT EXISTS idx_analysis_artifact_derivations_source
  ON analysis_artifact_derivations(source_artifact_id, created_at);

CREATE INDEX IF NOT EXISTS idx_analysis_artifact_derivations_dossier
  ON analysis_artifact_derivations(dossier_id, run_id, topic_id);
