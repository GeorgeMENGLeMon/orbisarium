CREATE TABLE IF NOT EXISTS foresight_calibration_aggregates (
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  domain TEXT NOT NULL,
  horizon_bucket TEXT NOT NULL,
  confidence_bucket TEXT NOT NULL,
  evidence_quality_bucket TEXT NOT NULL,
  resolved_count INTEGER NOT NULL CHECK (resolved_count >= 0),
  mean_brier_score REAL NOT NULL CHECK (mean_brier_score >= 0),
  updated_at TEXT NOT NULL,
  PRIMARY KEY (
    dossier_id,
    domain,
    horizon_bucket,
    confidence_bucket,
    evidence_quality_bucket
  )
);

CREATE INDEX IF NOT EXISTS idx_foresight_calibration_domain_horizon
  ON foresight_calibration_aggregates(domain, horizon_bucket);
