CREATE TABLE IF NOT EXISTS foresight_operations (
  operation_key TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  request_sha256 TEXT NOT NULL,
  source_snapshot_id TEXT NOT NULL,
  source_snapshot_sha256 TEXT NOT NULL,
  candidate_sha256 TEXT,
  status TEXT NOT NULL,
  forecast_id TEXT,
  action_id TEXT,
  completion_event_id TEXT,
  successor_snapshot_id TEXT,
  result_json TEXT NOT NULL,
  error_type TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_foresight_operations_dossier_status
  ON foresight_operations(dossier_id, status, updated_at);

CREATE TABLE IF NOT EXISTS foresight_contract_envelopes (
  record_type TEXT NOT NULL,
  record_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  payload_sha256 TEXT NOT NULL,
  invocation_receipt_id TEXT NOT NULL,
  invocation_expectation_json TEXT NOT NULL,
  envelope_hmac_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (record_type, record_id)
);

CREATE INDEX IF NOT EXISTS idx_foresight_contract_envelopes_dossier
  ON foresight_contract_envelopes(dossier_id, record_type, created_at);

CREATE TABLE IF NOT EXISTS foresight_resolution_outbox (
  outbox_id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  forecast_id TEXT NOT NULL,
  resolution_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  event_payload_json TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  published_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_foresight_resolution_outbox_status
  ON foresight_resolution_outbox(status, created_at);
