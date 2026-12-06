CREATE TABLE IF NOT EXISTS opportunity_events (
  id TEXT PRIMARY KEY,
  normalized_event_id TEXT NOT NULL,
  source_id TEXT,
  origin_run_id TEXT NOT NULL,
  last_seen_run_id TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  official_url TEXT,
  action_url TEXT,
  title TEXT NOT NULL,
  organizer TEXT,
  event_type TEXT NOT NULL,
  lifecycle_status TEXT NOT NULL,
  verification_status TEXT NOT NULL,
  application_open_at TEXT,
  deadline_at TEXT,
  deadline_timezone TEXT,
  event_start_at TEXT,
  event_end_at TEXT,
  eligibility_json TEXT NOT NULL,
  benefits_json TEXT NOT NULL,
  deliverables_json TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  source_urls_json TEXT NOT NULL,
  uncertainty_json TEXT NOT NULL,
  content_fingerprint TEXT NOT NULL,
  event_json TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  next_check_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunity_matches (
  event_id TEXT NOT NULL REFERENCES opportunity_events(id) ON DELETE CASCADE,
  profile_id TEXT NOT NULL,
  eligibility_status TEXT NOT NULL,
  fit_score REAL NOT NULL CHECK (fit_score >= 0 AND fit_score <= 1),
  fit_dimensions_json TEXT NOT NULL,
  matched_reasons_json TEXT NOT NULL,
  gaps_json TEXT NOT NULL,
  rationale TEXT NOT NULL,
  profile_snapshot_json TEXT NOT NULL,
  assessed_at TEXT NOT NULL,
  PRIMARY KEY (event_id, profile_id)
);

CREATE TABLE IF NOT EXISTS opportunity_preparation_steps (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES opportunity_events(id) ON DELETE CASCADE,
  sequence_no INTEGER NOT NULL,
  phase TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'planned',
  due_at TEXT,
  deliverable TEXT,
  dependency_ids_json TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  step_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (event_id, sequence_no)
);

CREATE TABLE IF NOT EXISTS opportunity_reminders (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES opportunity_events(id) ON DELETE CASCADE,
  reminder_kind TEXT NOT NULL,
  remind_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'scheduled',
  delivery_targets_json TEXT NOT NULL,
  reminder_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (event_id, reminder_kind)
);

CREATE TABLE IF NOT EXISTS opportunity_trackers (
  event_id TEXT PRIMARY KEY REFERENCES opportunity_events(id) ON DELETE CASCADE,
  status TEXT NOT NULL,
  cadence_hours INTEGER NOT NULL CHECK (cadence_hours > 0),
  source_urls_json TEXT NOT NULL,
  last_checked_at TEXT NOT NULL,
  next_check_at TEXT NOT NULL,
  last_fingerprint TEXT NOT NULL,
  change_state TEXT NOT NULL,
  tracker_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_opportunity_events_deadline
  ON opportunity_events(lifecycle_status, deadline_at);
CREATE INDEX IF NOT EXISTS idx_opportunity_events_source
  ON opportunity_events(source_id, normalized_event_id);
CREATE INDEX IF NOT EXISTS idx_opportunity_matches_fit
  ON opportunity_matches(eligibility_status, fit_score);
CREATE INDEX IF NOT EXISTS idx_opportunity_preparation_due
  ON opportunity_preparation_steps(status, due_at);
CREATE INDEX IF NOT EXISTS idx_opportunity_reminders_due
  ON opportunity_reminders(status, remind_at);
CREATE INDEX IF NOT EXISTS idx_opportunity_trackers_next
  ON opportunity_trackers(status, next_check_at);
