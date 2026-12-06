CREATE TABLE IF NOT EXISTS source_dispatch_state (
  source_id TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  next_due_at TEXT NOT NULL,
  last_attempt_at TEXT,
  last_success_at TEXT,
  last_success_content_sha256 TEXT,
  etag TEXT,
  last_modified TEXT,
  activity_ewma REAL NOT NULL DEFAULT 0,
  failure_ewma REAL NOT NULL DEFAULT 0,
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  cost_ewma_ms REAL NOT NULL DEFAULT 0,
  cost_ewma_bytes REAL NOT NULL DEFAULT 0,
  cost_ewma_requests REAL NOT NULL DEFAULT 1,
  unchanged_streak INTEGER NOT NULL DEFAULT 0,
  cooldown_until TEXT,
  circuit_state TEXT NOT NULL DEFAULT 'closed',
  lease_owner TEXT,
  lease_batch_id TEXT,
  lease_expires_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  CHECK (circuit_state IN ('closed', 'open', 'half_open')),
  CHECK (consecutive_failures >= 0),
  CHECK (unchanged_streak >= 0)
);

CREATE TABLE IF NOT EXISTS source_dispatch_attempts (
  id TEXT PRIMARY KEY,
  batch_id TEXT NOT NULL,
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  started_at TEXT NOT NULL,
  completed_at TEXT NOT NULL,
  status TEXT NOT NULL,
  request_count INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL,
  bytes_received INTEGER NOT NULL,
  new_document_count INTEGER NOT NULL,
  updated_document_count INTEGER NOT NULL,
  unchanged_document_count INTEGER NOT NULL,
  error_type TEXT,
  retry_after_seconds INTEGER,
  raw_json TEXT NOT NULL,
  UNIQUE (batch_id, source_id),
  CHECK (request_count >= 0),
  CHECK (duration_ms >= 0),
  CHECK (bytes_received >= 0)
);

CREATE INDEX IF NOT EXISTS idx_source_dispatch_due
  ON source_dispatch_state(next_due_at, circuit_state, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_source_dispatch_lease
  ON source_dispatch_state(lease_batch_id, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_source_dispatch_attempts_source
  ON source_dispatch_attempts(source_id, completed_at DESC);
