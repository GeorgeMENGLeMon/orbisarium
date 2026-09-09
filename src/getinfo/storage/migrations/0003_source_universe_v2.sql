CREATE TABLE IF NOT EXISTS source_universe_sources (
  id TEXT PRIMARY KEY,
  identity_key TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL,
  source_type TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  lifecycle_status TEXT NOT NULL,
  trust_ceiling TEXT NOT NULL,
  parent_entity_id TEXT,
  privacy_scope TEXT NOT NULL,
  quality_json TEXT NOT NULL,
  admission_json TEXT NOT NULL,
  refresh_policy_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_universe_channels (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES source_universe_sources(id) ON DELETE RESTRICT,
  channel_type TEXT NOT NULL,
  canonical_url TEXT NOT NULL,
  platform TEXT NOT NULL,
  handle TEXT,
  verification_status TEXT NOT NULL,
  capture_method TEXT,
  privacy_scope TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(source_id, channel_type, canonical_url)
);

CREATE TABLE IF NOT EXISTS source_identity_aliases_v2 (
  alias_source_id TEXT PRIMARY KEY,
  canonical_source_id TEXT NOT NULL REFERENCES source_universe_sources(id) ON DELETE RESTRICT,
  identity_key TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_identity_evidence (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES source_universe_sources(id) ON DELETE RESTRICT,
  evidence_type TEXT NOT NULL,
  source_url TEXT NOT NULL,
  claim_text TEXT NOT NULL,
  confidence REAL NOT NULL,
  verified INTEGER NOT NULL,
  independent INTEGER NOT NULL,
  observed_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_quality_assessments (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES source_universe_sources(id) ON DELETE RESTRICT,
  policy_version TEXT NOT NULL,
  quality_json TEXT NOT NULL,
  admission_json TEXT NOT NULL,
  assessed_at TEXT NOT NULL,
  UNIQUE(source_id, policy_version, assessed_at)
);

CREATE TABLE IF NOT EXISTS source_capture_receipts_v2 (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES source_universe_sources(id) ON DELETE RESTRICT,
  success INTEGER NOT NULL,
  captured_at TEXT NOT NULL,
  method TEXT NOT NULL,
  content_sha256 TEXT,
  body_bytes INTEGER NOT NULL,
  status_code INTEGER,
  error_type TEXT,
  privacy_scope TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_discovery_candidates_v2 (
  id TEXT PRIMARY KEY,
  parent_entity_id TEXT NOT NULL,
  target_entity_id TEXT NOT NULL,
  target_entity_type TEXT NOT NULL,
  display_name TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  discovery_path_json TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  source_url TEXT NOT NULL,
  expected_information_gain REAL NOT NULL,
  source_gap_served TEXT NOT NULL,
  cost INTEGER NOT NULL,
  trust_ceiling TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(parent_entity_id, target_entity_id, edge_type)
);

CREATE TABLE IF NOT EXISTS source_coverage_snapshots_v2 (
  id TEXT PRIMARY KEY,
  generated_at TEXT NOT NULL,
  source_count INTEGER NOT NULL,
  active_count INTEGER NOT NULL,
  dimensions_json TEXT NOT NULL,
  gaps_json TEXT NOT NULL,
  stale_source_ids_json TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_document_records_v2 (
  id TEXT PRIMARY KEY,
  canonical_url TEXT NOT NULL UNIQUE,
  source_id TEXT,
  title TEXT,
  author TEXT,
  publisher TEXT,
  privacy_scope TEXT NOT NULL,
  rights_basis TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_document_versions_v2 (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES source_document_records_v2(id) ON DELETE RESTRICT,
  version_number INTEGER NOT NULL,
  content_sha256 TEXT NOT NULL,
  semantic_sha256 TEXT NOT NULL,
  object_path TEXT NOT NULL,
  content_type TEXT NOT NULL,
  byte_count INTEGER NOT NULL,
  capture_method TEXT NOT NULL,
  captured_at TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  rights_basis TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(document_id, version_number),
  UNIQUE(document_id, content_sha256)
);

CREATE TABLE IF NOT EXISTS source_document_representations_v2 (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES source_document_records_v2(id) ON DELETE RESTRICT,
  original_version_id TEXT NOT NULL REFERENCES source_document_versions_v2(id) ON DELETE RESTRICT,
  representation_type TEXT NOT NULL,
  cleaner_version TEXT NOT NULL,
  representation_sha256 TEXT NOT NULL,
  object_path TEXT NOT NULL,
  created_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(original_version_id, representation_type, cleaner_version, representation_sha256)
);

CREATE TABLE IF NOT EXISTS source_passage_anchors_v2 (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES source_document_records_v2(id) ON DELETE RESTRICT,
  version_id TEXT NOT NULL REFERENCES source_document_versions_v2(id) ON DELETE RESTRICT,
  representation_id TEXT REFERENCES source_document_representations_v2(id) ON DELETE RESTRICT,
  anchor_key TEXT NOT NULL,
  block_index INTEGER NOT NULL,
  block_type TEXT NOT NULL,
  start_offset INTEGER NOT NULL,
  end_offset INTEGER NOT NULL,
  text_sha256 TEXT NOT NULL,
  preview_text TEXT NOT NULL,
  created_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(version_id, anchor_key)
);

CREATE TABLE IF NOT EXISTS entity_profiles_v2 (
  entity_id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL,
  display_name TEXT NOT NULL,
  canonical_url TEXT,
  canonical_identity INTEGER NOT NULL,
  why_tracked TEXT NOT NULL,
  research_topics_json TEXT NOT NULL,
  idea_signatures_json TEXT NOT NULL,
  papers_json TEXT NOT NULL,
  projects_json TEXT NOT NULL,
  collaborators_json TEXT NOT NULL,
  recent_changes_json TEXT NOT NULL,
  unresolved_gaps_json TEXT NOT NULL,
  education_json TEXT NOT NULL,
  employment_json TEXT NOT NULL,
  citations_json TEXT NOT NULL,
  code_repositories_json TEXT NOT NULL,
  talks_json TEXT NOT NULL,
  courses_json TEXT NOT NULL,
  blogs_json TEXT NOT NULL,
  programs_json TEXT NOT NULL,
  people_movements_json TEXT NOT NULL,
  hiring_signals_json TEXT NOT NULL,
  benchmarks_json TEXT NOT NULL,
  releases_json TEXT NOT NULL,
  patents_json TEXT NOT NULL,
  grants_json TEXT NOT NULL,
  partnerships_json TEXT NOT NULL,
  capex_signals_json TEXT NOT NULL,
  filings_json TEXT NOT NULL,
  resource_allocation_signals_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_profile_channels_v2 (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES entity_profiles_v2(entity_id) ON DELETE RESTRICT,
  channel_type TEXT NOT NULL,
  url TEXT NOT NULL,
  handle TEXT,
  verification_status TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(entity_id, channel_type, url)
);

CREATE TABLE IF NOT EXISTS entity_profile_claims_v2 (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES entity_profiles_v2(entity_id) ON DELETE RESTRICT,
  claim_type TEXT NOT NULL,
  claim_value TEXT NOT NULL,
  valid_from TEXT,
  valid_to TEXT,
  confidence REAL NOT NULL,
  verification_status TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_source_universe_status
  ON source_universe_sources(lifecycle_status, source_type);
CREATE INDEX IF NOT EXISTS idx_source_universe_entity
  ON source_universe_sources(parent_entity_id, lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_source_channels_source
  ON source_universe_channels(source_id, channel_type);
CREATE INDEX IF NOT EXISTS idx_source_aliases_canonical
  ON source_identity_aliases_v2(canonical_source_id, identity_key);
CREATE INDEX IF NOT EXISTS idx_source_identity_source
  ON source_identity_evidence(source_id, verified, independent);
CREATE INDEX IF NOT EXISTS idx_source_capture_source
  ON source_capture_receipts_v2(source_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_source_discovery_status
  ON source_discovery_candidates_v2(status, expected_information_gain);
CREATE INDEX IF NOT EXISTS idx_document_versions_document
  ON source_document_versions_v2(document_id, version_number);
CREATE INDEX IF NOT EXISTS idx_document_representations_document
  ON source_document_representations_v2(document_id, created_at);
CREATE INDEX IF NOT EXISTS idx_passage_anchors_document
  ON source_passage_anchors_v2(document_id, version_id, block_index);
CREATE INDEX IF NOT EXISTS idx_profile_channels_entity
  ON entity_profile_channels_v2(entity_id, channel_type);
CREATE INDEX IF NOT EXISTS idx_profile_claims_entity
  ON entity_profile_claims_v2(entity_id, claim_type, verification_status);
