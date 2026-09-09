-- Integration dependency: this migration requires integrated migration 0015
-- (Task12 governed foresight operations) immediately before it in the branch
-- manifest. It is not independently cherry-pickable as a standalone patch.

CREATE TABLE IF NOT EXISTS paper_atlas_repository_identity (
  namespace TEXT PRIMARY KEY,
  repository_uuid TEXT NOT NULL UNIQUE,
  database_name TEXT NOT NULL,
  schema_name TEXT NOT NULL,
  search_path TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_identity_scope_locks (
  dossier_id TEXT NOT NULL
    REFERENCES research_dossiers(id) ON DELETE CASCADE,
  privacy_scope TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
  PRIMARY KEY (dossier_id, privacy_scope)
);

CREATE TABLE IF NOT EXISTS paper_source_chunk_versions (
  source_chunk_version_id TEXT PRIMARY KEY,
  source_document_id TEXT NOT NULL
    REFERENCES source_documents(id) ON DELETE RESTRICT,
  document_chunk_id TEXT NOT NULL
    REFERENCES document_chunks(id) ON DELETE RESTRICT,
  source_text TEXT NOT NULL,
  char_count INTEGER NOT NULL CHECK (char_count >= 0),
  stored_content_hash TEXT NOT NULL,
  source_content_sha256 TEXT NOT NULL UNIQUE,
  retained_at TEXT NOT NULL,
  UNIQUE (document_chunk_id, stored_content_hash)
);

CREATE INDEX IF NOT EXISTS idx_paper_source_chunk_versions_chunk
  ON paper_source_chunk_versions(document_chunk_id, retained_at);

CREATE TABLE IF NOT EXISTS paper_source_extractions (
  extraction_id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL
    REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  privacy_scope TEXT NOT NULL,
  purpose TEXT NOT NULL,
  kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  object_id TEXT NOT NULL,
  predicate TEXT NOT NULL,
  source_evidence_id TEXT NOT NULL,
  source_document_id TEXT NOT NULL
    REFERENCES source_documents(id) ON DELETE RESTRICT,
  document_chunk_id TEXT NOT NULL
    REFERENCES document_chunks(id) ON DELETE RESTRICT,
  source_chunk_version_id TEXT NOT NULL
    REFERENCES paper_source_chunk_versions(source_chunk_version_id)
    ON DELETE RESTRICT,
  span_start INTEGER NOT NULL CHECK (span_start >= 0),
  span_end INTEGER NOT NULL CHECK (span_end > span_start),
  source_span TEXT NOT NULL,
  source_content_sha256 TEXT NOT NULL,
  claim_payload_json TEXT NOT NULL,
  claim_payload_sha256 TEXT NOT NULL,
  claim_bindings_json TEXT NOT NULL,
  transform_receipt_json TEXT NOT NULL,
  transform_receipt_sha256 TEXT NOT NULL,
  extraction_sha256 TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_paper_source_extraction_contract
  ON paper_source_extractions(
    dossier_id,
    privacy_scope,
    purpose,
    subject_id,
    object_id,
    predicate,
    source_evidence_id,
    claim_payload_sha256
  );

CREATE TABLE IF NOT EXISTS paper_authority_receipts (
  id TEXT PRIMARY KEY,
  issuer_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL
    REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  privacy_scope TEXT NOT NULL,
  purpose TEXT NOT NULL,
  kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  object_id TEXT NOT NULL,
  predicate TEXT NOT NULL,
  extraction_id TEXT
    REFERENCES paper_source_extractions(extraction_id) ON DELETE RESTRICT,
  source_evidence_id TEXT,
  source_document_id TEXT,
  document_chunk_id TEXT,
  source_chunk_version_id TEXT
    REFERENCES paper_source_chunk_versions(source_chunk_version_id)
    ON DELETE RESTRICT,
  source_span TEXT NOT NULL,
  source_content_sha256 TEXT NOT NULL,
  transform_receipt_sha256 TEXT,
  canonical_source_id TEXT,
  canonical_work_id TEXT,
  input_receipt_ids_json TEXT NOT NULL,
  claim_payload_json TEXT NOT NULL,
  claim_payload_sha256 TEXT NOT NULL,
  claim_sha256 TEXT NOT NULL,
  issued_at TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL UNIQUE,
  signature_sha256 TEXT NOT NULL,
  CHECK (
    (extraction_id IS NULL AND source_chunk_version_id IS NULL)
    OR
    (extraction_id IS NOT NULL AND source_chunk_version_id IS NOT NULL)
  )
);

CREATE INDEX IF NOT EXISTS idx_paper_authority_receipts_dossier_purpose
  ON paper_authority_receipts(dossier_id, purpose, predicate);
CREATE INDEX IF NOT EXISTS idx_paper_authority_receipts_source_evidence
  ON paper_authority_receipts(source_evidence_id, dossier_id);
CREATE INDEX IF NOT EXISTS idx_paper_authority_receipts_canonical_work
  ON paper_authority_receipts(canonical_work_id, dossier_id);
CREATE INDEX IF NOT EXISTS idx_paper_authority_receipts_source_version
  ON paper_authority_receipts(source_chunk_version_id, dossier_id);

CREATE TABLE IF NOT EXISTS paper_identity_authority (
  dossier_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  paper_id TEXT NOT NULL,
  issuer_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  signature_sha256 TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK (revision >= 1),
  predecessor_receipt_sha256 TEXT,
  PRIMARY KEY (dossier_id, privacy_scope, paper_id)
);

CREATE TABLE IF NOT EXISTS paper_identity_authority_history (
  dossier_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  paper_id TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK (revision >= 1),
  issuer_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  signature_sha256 TEXT NOT NULL,
  PRIMARY KEY (dossier_id, privacy_scope, paper_id, revision),
  UNIQUE (dossier_id, privacy_scope, receipt_sha256)
);

CREATE INDEX IF NOT EXISTS idx_paper_identity_history_receipt
  ON paper_identity_authority_history(
    dossier_id,
    privacy_scope,
    receipt_sha256
  );

CREATE TABLE IF NOT EXISTS paper_identity_hard_id_ownership (
  dossier_id TEXT NOT NULL
    REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  privacy_scope TEXT NOT NULL,
  hard_id_kind TEXT NOT NULL
    CHECK (hard_id_kind IN ('doi', 'arxiv', 'openreview', 'openalex')),
  hard_id_value TEXT NOT NULL,
  paper_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (
    dossier_id,
    privacy_scope,
    hard_id_kind,
    hard_id_value
  ),
  UNIQUE (
    dossier_id,
    privacy_scope,
    paper_id,
    hard_id_kind
  )
);

CREATE INDEX IF NOT EXISTS idx_paper_identity_hard_id_owner
  ON paper_identity_hard_id_ownership(
    dossier_id,
    privacy_scope,
    paper_id
  );

CREATE TABLE IF NOT EXISTS paper_identity_redirect_authority (
  dossier_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  source_paper_id TEXT NOT NULL,
  target_paper_id TEXT NOT NULL,
  issuer_id TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  signature_sha256 TEXT NOT NULL,
  PRIMARY KEY (dossier_id, privacy_scope, source_paper_id)
);

CREATE INDEX IF NOT EXISTS idx_paper_identity_redirect_target
  ON paper_identity_redirect_authority(
    dossier_id,
    privacy_scope,
    target_paper_id
  );

ALTER TABLE paper_edges
  ADD COLUMN relation_receipt_id TEXT
    REFERENCES paper_authority_receipts(id) ON DELETE RESTRICT;
ALTER TABLE paper_edges
  ADD COLUMN relation_receipt_issuer_id TEXT;
ALTER TABLE paper_edges
  ADD COLUMN relation_receipt_sha256 TEXT;
ALTER TABLE paper_edges
  ADD COLUMN relation_receipt_signature_sha256 TEXT;

CREATE INDEX IF NOT EXISTS idx_paper_edges_relation_receipt
  ON paper_edges(relation_receipt_id, atlas_id);
