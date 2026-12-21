"""Clean 4-layer SQLite Schema DDL (SQLite WAL + CAS blobs + FTS5).

Layers:
  1. D1 Immutable Source Layer: documents, document_versions, passage_anchors, media_blobs, documents_fts
  2. Entity & Graph Layer (Living Library): entities, entity_channels, entity_edges
  3. Kernel Feature & Feedback Layer: entity_trust, feature_snapshots, user_interactions
  4. D2 Append-Only Research & Agent Layer: agent_runs, proposals, judgments
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = "v2.0"

SCHEMA_DDL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- ============================================================
-- Layer 1 · D1 Immutable Source & Version Layer
-- ============================================================
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  canonical_url TEXT UNIQUE NOT NULL,
  source_kind TEXT NOT NULL
    CHECK (source_kind IN ('rss', 'atom', 'arxiv', 'github_release', 'openalex', 'clip', 'manual')),
  privacy_scope TEXT NOT NULL DEFAULT 'public'
    CHECK (privacy_scope IN ('public', 'private')),
  publisher_entity_id TEXT,
  channel_id TEXT,
  current_version_id TEXT,
  first_seen_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_updated ON documents(updated_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_documents_channel ON documents(channel_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS document_versions (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_num INTEGER NOT NULL,
  prev_version_id TEXT REFERENCES document_versions(id),
  title TEXT NOT NULL,
  author TEXT,
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  content_sha256 TEXT NOT NULL,
  raw_sha256 TEXT NOT NULL,
  body_blob_path TEXT NOT NULL,
  raw_blob_path TEXT,
  diff_summary TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE(document_id, version_num),
  UNIQUE(document_id, content_sha256)
);
CREATE INDEX IF NOT EXISTS idx_doc_versions_doc ON document_versions(document_id, version_num DESC);

CREATE TABLE IF NOT EXISTS passage_anchors (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  content_sha256 TEXT NOT NULL,
  block_id TEXT NOT NULL,
  start_utf16 INTEGER NOT NULL CHECK (start_utf16 >= 0),
  end_utf16 INTEGER NOT NULL CHECK (end_utf16 > start_utf16),
  quote_text TEXT NOT NULL,
  quote_sha256 TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_anchors_ver ON passage_anchors(document_id, version_id, content_sha256);

CREATE TABLE IF NOT EXISTS media_blobs (
  sha256 TEXT PRIMARY KEY,
  mime_type TEXT NOT NULL,
  byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
  blob_path TEXT NOT NULL,
  source_url TEXT,
  privacy_scope TEXT NOT NULL DEFAULT 'public'
    CHECK (privacy_scope IN ('public', 'private')),
  created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
  document_id UNINDEXED,
  version_id UNINDEXED,
  privacy_scope UNINDEXED,
  title,
  author,
  body_text,
  tokenize = 'unicode61'
);

-- ============================================================
-- Layer 2 · Entity & Graph Layer (Living Library)
-- ============================================================
CREATE TABLE IF NOT EXISTS entities (
  id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL
    CHECK (entity_type IN ('person', 'organization', 'lab', 'seminar', 'repo', 'concept')),
  canonical_name TEXT NOT NULL,
  aliases_json TEXT NOT NULL DEFAULT '[]',
  disambiguation_note TEXT,
  external_ids_json TEXT NOT NULL DEFAULT '{}',
  follow_state TEXT NOT NULL DEFAULT 'candidate'
    CHECK (follow_state IN ('followed', 'candidate', 'muted', 'archived')),
  checked_on TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entities_follow ON entities(follow_state, entity_type);

CREATE TABLE IF NOT EXISTS entity_channels (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  channel_kind TEXT NOT NULL
    CHECK (channel_kind IN ('rss', 'atom', 'arxiv', 'github_release', 'openalex', 'website', 'blog', 'scholar', 'social', 'clip_origin')),
  source_role TEXT NOT NULL,
  url TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  channel_status TEXT NOT NULL DEFAULT 'unverified'
    CHECK (channel_status IN ('verified', 'unverified', 'blocked')),
  capture_mode TEXT NOT NULL DEFAULT 'manual_only'
    CHECK (capture_mode IN ('rss_verified', 'api_verified', 'rate_limited', 'manual_only', 'unverified')),
  verification_status TEXT NOT NULL DEFAULT 'unverified'
    CHECK (verification_status IN ('verified_identity', 'unverified', 'snapshot_only')),
  etag TEXT,
  last_modified TEXT,
  last_checked_at TEXT,
  last_error TEXT,
  note TEXT,
  UNIQUE(entity_id, canonical_url)
);
CREATE INDEX IF NOT EXISTS idx_channels_kind_status ON entity_channels(channel_kind, channel_status);

CREATE TABLE IF NOT EXISTS entity_edges (
  id TEXT PRIMARY KEY,
  source_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  target_entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  edge_type TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 1.0,
  status TEXT NOT NULL DEFAULT 'candidate'
    CHECK (status IN ('confirmed', 'candidate', 'hypothesis')),
  is_collaboration INTEGER NOT NULL DEFAULT 0 CHECK (is_collaboration IN (0, 1)),
  evidence_url TEXT,
  evidence_version_id TEXT REFERENCES document_versions(id) ON DELETE SET NULL,
  note TEXT,
  checked_on TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edges_src_dst ON entity_edges(source_entity_id, target_entity_id, status);

-- ============================================================
-- Layer 3 · Kernel Feature & Feedback Layer
-- ============================================================
CREATE TABLE IF NOT EXISTS entity_trust (
  entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,
  seed_role TEXT NOT NULL DEFAULT 'none'
    CHECK (seed_role IN ('positive', 'negative', 'none')),
  ppr_score REAL NOT NULL DEFAULT 0.0,
  hop_distance INTEGER,
  computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feature_snapshots (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  track TEXT NOT NULL
    CHECK (track IN ('trusted_primary', 'breaking_cross_source', 'learning_course', 'exploration_counterexample')),
  features_json TEXT NOT NULL,
  final_score REAL NOT NULL,
  tier TEXT NOT NULL CHECK (tier IN ('hot', 'warm', 'cold')),
  score_version TEXT NOT NULL,
  computed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_features_ver ON feature_snapshots(version_id, computed_at DESC);

CREATE TABLE IF NOT EXISTS user_interactions (
  id TEXT PRIMARY KEY,
  action TEXT NOT NULL
    CHECK (action IN ('save', 'unsave', 'annotate', 'boost', 'mute', 'skip', 'follow', 'unfollow')),
  document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
  version_id TEXT REFERENCES document_versions(id) ON DELETE SET NULL,
  entity_id TEXT REFERENCES entities(id) ON DELETE SET NULL,
  snapshot_id TEXT REFERENCES feature_snapshots(id) ON DELETE SET NULL,
  context_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interactions_time ON user_interactions(created_at DESC);

-- ============================================================
-- Layer 4 · D2 Append-Only Research & Agent Layer
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_runs (
  id TEXT PRIMARY KEY,
  task_kind TEXT NOT NULL,
  runner_kind TEXT NOT NULL
    CHECK (runner_kind IN ('deterministic', 'ollama_local', 'openai_api')),
  status TEXT NOT NULL
    CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'blocked_privacy', 'blocked_budget')),
  privacy_guard_passed INTEGER NOT NULL DEFAULT 1 CHECK (privacy_guard_passed IN (0, 1)),
  estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
  actual_cost_usd REAL NOT NULL DEFAULT 0.0,
  input_refs_json TEXT NOT NULL DEFAULT '[]',
  error_message TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY,
  agent_run_id TEXT REFERENCES agent_runs(id) ON DELETE SET NULL,
  proposal_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'pending_review'
    CHECK (review_status IN ('pending_review', 'approved', 'rejected', 'superseded')),
  reviewed_by TEXT,
  reviewed_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proposals_status ON proposals(review_status, created_at DESC);

CREATE TABLE IF NOT EXISTS judgments (
  id TEXT PRIMARY KEY,
  topic_key TEXT NOT NULL,
  claim_text TEXT NOT NULL,
  epistemic_tag TEXT NOT NULL
    CHECK (epistemic_tag IN ('vendor_claim', 'independent_user', 'prior_counterexample', 'unverified', 'reviewed_judgment')),
  evidence_refs_json TEXT NOT NULL,
  supersedes_judgment_id TEXT REFERENCES judgments(id),
  created_at TEXT NOT NULL
);
"""


def init_v2_db(db_path: Path) -> sqlite3.Connection:
    """Initialize the independent 4-layer V2 SQLite database in WAL mode."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.executescript(SCHEMA_DDL)
    conn.execute(
        "INSERT OR REPLACE INTO schema_meta(key, value) VALUES('schema_version', ?)",
        (SCHEMA_VERSION,),
    )
    conn.commit()
    return conn
