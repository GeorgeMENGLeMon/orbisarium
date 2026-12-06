CREATE TABLE IF NOT EXISTS research_processes (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL,
  parent_process_id TEXT,
  process_type TEXT NOT NULL,
  objective TEXT NOT NULL,
  state TEXT NOT NULL,
  priority_score REAL NOT NULL,
  priority_tier TEXT NOT NULL,
  autonomy_lease_id TEXT,
  context_snapshot_id TEXT,
  evidence_ids_json TEXT NOT NULL,
  dependencies_json TEXT NOT NULL,
  budget_json TEXT NOT NULL,
  deadline TEXT,
  checkpoint_json TEXT NOT NULL,
  attempts INTEGER NOT NULL,
  blockers_json TEXT NOT NULL,
  result_refs_json TEXT NOT NULL,
  version INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_interrupts (
  id TEXT PRIMARY KEY,
  dedupe_key TEXT NOT NULL UNIQUE,
  dossier_id TEXT,
  interrupt_type TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  state TEXT NOT NULL,
  priority_json TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  occurrence_count INTEGER NOT NULL,
  consumed_by_process_id TEXT
);

CREATE TABLE IF NOT EXISTS autonomy_leases (
  id TEXT PRIMARY KEY,
  principal TEXT NOT NULL,
  purpose TEXT NOT NULL,
  state TEXT NOT NULL,
  dossier_ids_json TEXT NOT NULL,
  allowed_capabilities_json TEXT NOT NULL,
  allowed_paths_json TEXT NOT NULL,
  allowed_services_json TEXT NOT NULL,
  allowed_network_scopes_json TEXT NOT NULL,
  privacy_scopes_json TEXT NOT NULL,
  max_model_cost_usd REAL NOT NULL,
  max_compute_cost_usd REAL NOT NULL,
  max_wall_seconds INTEGER NOT NULL,
  rollback_anchor TEXT,
  public_side_effects INTEGER NOT NULL,
  parent_lease_id TEXT,
  issued_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cognitive_decisions (
  id TEXT PRIMARY KEY,
  process_id TEXT NOT NULL,
  operation TEXT NOT NULL,
  decision_summary TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  uncertainty REAL NOT NULL,
  proposed_syscalls_json TEXT NOT NULL,
  child_workflow_requests_json TEXT NOT NULL,
  expected_information_gain REAL NOT NULL,
  stop_or_continue TEXT NOT NULL,
  created_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_process_events (
  id TEXT PRIMARY KEY,
  process_id TEXT NOT NULL,
  sequence_no INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_id TEXT,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(process_id, sequence_no)
);

CREATE INDEX IF NOT EXISTS idx_research_processes_state_priority_updated
  ON research_processes(state, priority_score DESC, updated_at);
CREATE INDEX IF NOT EXISTS idx_research_processes_dossier
  ON research_processes(dossier_id, state, updated_at);
CREATE INDEX IF NOT EXISTS idx_research_processes_parent
  ON research_processes(parent_process_id, state);
CREATE INDEX IF NOT EXISTS idx_research_interrupts_state_seen
  ON research_interrupts(state, last_seen_at);
CREATE INDEX IF NOT EXISTS idx_research_interrupts_dedupe
  ON research_interrupts(dedupe_key);
CREATE INDEX IF NOT EXISTS idx_autonomy_leases_state_expiry
  ON autonomy_leases(state, expires_at);
CREATE INDEX IF NOT EXISTS idx_cognitive_decisions_process
  ON cognitive_decisions(process_id, created_at);
CREATE INDEX IF NOT EXISTS idx_research_process_events_sequence
  ON research_process_events(process_id, sequence_no);
