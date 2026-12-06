CREATE TABLE IF NOT EXISTS research_dossiers (
  id TEXT PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  thesis TEXT NOT NULL,
  status TEXT NOT NULL,
  maturity TEXT NOT NULL,
  priority TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  primary_topic_id TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_evidence (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  evidence_id TEXT NOT NULL,
  evidence_type TEXT NOT NULL,
  ref_type TEXT NOT NULL,
  ref_id TEXT NOT NULL,
  source_document_id TEXT,
  document_chunk_id TEXT,
  relation_type TEXT NOT NULL,
  claim_type TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  privacy_scope TEXT NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  added_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(dossier_id, evidence_id, relation_type)
);

CREATE TABLE IF NOT EXISTS dossier_questions (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  parent_question_id TEXT REFERENCES dossier_questions(id) ON DELETE RESTRICT,
  question_text TEXT NOT NULL,
  status TEXT NOT NULL,
  priority TEXT NOT NULL,
  depth INTEGER NOT NULL DEFAULT 0,
  answer_summary TEXT,
  evidence_ids_json TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_claims (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  question_id TEXT REFERENCES dossier_questions(id) ON DELETE RESTRICT,
  statement TEXT NOT NULL,
  claim_type TEXT NOT NULL,
  status TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  evidence_ids_json TEXT NOT NULL,
  contradiction_ids_json TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_hypotheses (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  question_id TEXT REFERENCES dossier_questions(id) ON DELETE RESTRICT,
  title TEXT NOT NULL,
  statement TEXT NOT NULL,
  status TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  falsification_criteria TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_forecasts (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  hypothesis_id TEXT REFERENCES dossier_hypotheses(id) ON DELETE RESTRICT,
  title TEXT NOT NULL,
  forecast_text TEXT NOT NULL,
  horizon TEXT NOT NULL,
  status TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  trigger_conditions_json TEXT NOT NULL,
  disconfirming_conditions_json TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_actions (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  action_type TEXT NOT NULL,
  status TEXT NOT NULL,
  priority TEXT NOT NULL,
  objective TEXT NOT NULL,
  target_ref_type TEXT,
  target_ref_id TEXT,
  assigned_agent_id TEXT,
  privacy_scope TEXT NOT NULL,
  success_criteria_json TEXT NOT NULL,
  due_at TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_events (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  sequence_no INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_id TEXT,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(dossier_id, sequence_no)
);

CREATE TABLE IF NOT EXISTS dossier_snapshots (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  dossier_version INTEGER NOT NULL,
  event_sequence_no INTEGER NOT NULL,
  snapshot_json TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(dossier_id, dossier_version),
  UNIQUE(dossier_id, event_sequence_no)
);

CREATE INDEX IF NOT EXISTS idx_research_dossiers_status_priority
  ON research_dossiers(status, priority);
CREATE INDEX IF NOT EXISTS idx_research_dossiers_topic
  ON research_dossiers(primary_topic_id, status);
CREATE INDEX IF NOT EXISTS idx_research_dossiers_updated
  ON research_dossiers(updated_at);
CREATE INDEX IF NOT EXISTS idx_dossier_evidence_dossier
  ON dossier_evidence(dossier_id, position);
CREATE INDEX IF NOT EXISTS idx_dossier_evidence_evidence_id
  ON dossier_evidence(evidence_id);
CREATE INDEX IF NOT EXISTS idx_dossier_evidence_ref
  ON dossier_evidence(ref_type, ref_id);
CREATE INDEX IF NOT EXISTS idx_dossier_questions_status
  ON dossier_questions(dossier_id, status, priority);
CREATE INDEX IF NOT EXISTS idx_dossier_claims_status
  ON dossier_claims(dossier_id, status, claim_type);
CREATE INDEX IF NOT EXISTS idx_dossier_hypotheses_status
  ON dossier_hypotheses(dossier_id, status, confidence);
CREATE INDEX IF NOT EXISTS idx_dossier_forecasts_status
  ON dossier_forecasts(dossier_id, status, horizon);
CREATE INDEX IF NOT EXISTS idx_dossier_actions_status
  ON dossier_actions(dossier_id, status, priority);
CREATE INDEX IF NOT EXISTS idx_dossier_events_sequence
  ON dossier_events(dossier_id, sequence_no);
CREATE INDEX IF NOT EXISTS idx_dossier_snapshots_created
  ON dossier_snapshots(dossier_id, created_at);
