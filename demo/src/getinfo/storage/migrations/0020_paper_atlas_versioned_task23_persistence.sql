CREATE UNIQUE INDEX IF NOT EXISTS
  idx_paper_atlas_versions_atlas_id_id
  ON paper_atlas_versions(atlas_id, id);

CREATE TABLE IF NOT EXISTS paper_atlas_task23_persistence_archive (
  archive_id TEXT PRIMARY KEY,
  source_table TEXT NOT NULL,
  legacy_id TEXT NOT NULL,
  archive_reason TEXT NOT NULL,
  atlas_id TEXT,
  source_atlas_version_id TEXT,
  dossier_id TEXT,
  focal_paper_id TEXT,
  privacy_scope TEXT,
  output_kind TEXT,
  status TEXT,
  payload_json TEXT,
  payload_sha256 TEXT,
  canonical_payload_sha256 TEXT,
  authority_issuer_id TEXT,
  authority_attestation_sha256 TEXT,
  identity_authority_receipt_sha256 TEXT,
  producer_receipt_id TEXT,
  receipt_json TEXT,
  receipt_sha256 TEXT,
  signature_sha256 TEXT,
  execution_record_id TEXT,
  execution_record_sha256 TEXT,
  canonical_source_root_sha256 TEXT,
  invocation_id TEXT,
  producer_kind TEXT,
  producer_version TEXT,
  request_sha256 TEXT,
  input_sha256 TEXT,
  code_identity_sha256 TEXT,
  record_json TEXT,
  record_sha256 TEXT,
  started_at TEXT,
  completed_at TEXT,
  error_type TEXT,
  created_at TEXT,
  archived_at TEXT NOT NULL,
  UNIQUE (source_table, legacy_id)
);

CREATE TABLE paper_atlas_task23_execution_records_v20 (
  source_atlas_version_id TEXT NOT NULL,
  id TEXT NOT NULL,
  invocation_id TEXT NOT NULL,
  atlas_id TEXT NOT NULL,
  output_kind TEXT NOT NULL,
  producer_kind TEXT NOT NULL,
  producer_version TEXT NOT NULL,
  request_sha256 TEXT NOT NULL,
  input_sha256 TEXT NOT NULL,
  code_identity_sha256 TEXT NOT NULL,
  status TEXT NOT NULL
    CHECK (status IN ('running', 'completed', 'failed')),
  record_json TEXT,
  record_sha256 TEXT,
  signature_sha256 TEXT,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  error_type TEXT,
  PRIMARY KEY (source_atlas_version_id, id),
  UNIQUE (atlas_id, source_atlas_version_id, invocation_id),
  FOREIGN KEY (atlas_id, source_atlas_version_id)
    REFERENCES paper_atlas_versions(atlas_id, id) ON DELETE RESTRICT
);

INSERT INTO paper_atlas_task23_execution_records_v20
  (source_atlas_version_id, id, invocation_id, atlas_id, output_kind,
   producer_kind, producer_version, request_sha256, input_sha256,
   code_identity_sha256, status, record_json, record_sha256,
   signature_sha256, started_at, completed_at, error_type)
SELECT
  execution.source_atlas_version_id,
  execution.id,
  execution.invocation_id,
  execution.atlas_id,
  execution.output_kind,
  execution.producer_kind,
  execution.producer_version,
  execution.request_sha256,
  execution.input_sha256,
  execution.code_identity_sha256,
  execution.status,
  execution.record_json,
  execution.record_sha256,
  execution.signature_sha256,
  execution.started_at,
  execution.completed_at,
  execution.error_type
FROM paper_atlas_task23_execution_records AS execution
JOIN paper_atlas_versions AS version
  ON version.id = execution.source_atlas_version_id
 AND version.atlas_id = execution.atlas_id
WHERE
  execution.status = 'running'
  OR (
    execution.status = 'failed'
    AND execution.completed_at IS NOT NULL
    AND execution.error_type IS NOT NULL
  )
  OR (
    execution.status = 'completed'
    AND execution.record_json IS NOT NULL
    AND execution.record_sha256 IS NOT NULL
    AND execution.signature_sha256 IS NOT NULL
    AND execution.completed_at IS NOT NULL
    AND EXISTS (
      SELECT 1
      FROM paper_atlas_task23_producer_receipts AS receipt
      WHERE receipt.execution_record_id = execution.id
        AND receipt.atlas_id = execution.atlas_id
        AND receipt.output_kind = execution.output_kind
        AND receipt.execution_record_sha256 = execution.record_sha256
        AND receipt.canonical_source_root_sha256 IS NOT NULL
    )
  );

INSERT INTO paper_atlas_task23_persistence_archive
  (archive_id, source_table, legacy_id, archive_reason, atlas_id,
   source_atlas_version_id, output_kind, status, signature_sha256,
   invocation_id, producer_kind, producer_version, request_sha256,
   input_sha256, code_identity_sha256, record_json, record_sha256,
   started_at, completed_at, error_type, archived_at)
SELECT
  'execution:' || execution.id,
  'paper_atlas_task23_execution_records',
  execution.id,
  CASE
    WHEN version.id IS NULL THEN 'invalid_source_atlas_version'
    WHEN execution.status NOT IN ('running', 'completed', 'failed')
      THEN 'unsupported_execution_status'
    WHEN execution.status = 'failed'
      AND (
        execution.completed_at IS NULL
        OR execution.error_type IS NULL
      )
      THEN 'incomplete_failed_execution'
    WHEN execution.status = 'completed'
      AND (
        execution.record_json IS NULL
        OR execution.record_sha256 IS NULL
        OR execution.signature_sha256 IS NULL
        OR execution.completed_at IS NULL
      )
      THEN 'incomplete_completed_execution'
    ELSE 'missing_completed_receipt_binding'
  END,
  execution.atlas_id,
  execution.source_atlas_version_id,
  execution.output_kind,
  execution.status,
  execution.signature_sha256,
  execution.invocation_id,
  execution.producer_kind,
  execution.producer_version,
  execution.request_sha256,
  execution.input_sha256,
  execution.code_identity_sha256,
  execution.record_json,
  execution.record_sha256,
  execution.started_at,
  execution.completed_at,
  execution.error_type,
  CURRENT_TIMESTAMP
FROM paper_atlas_task23_execution_records AS execution
LEFT JOIN paper_atlas_versions AS version
  ON version.id = execution.source_atlas_version_id
 AND version.atlas_id = execution.atlas_id
WHERE NOT EXISTS (
  SELECT 1
  FROM paper_atlas_task23_execution_records_v20 AS active
  WHERE active.source_atlas_version_id =
          execution.source_atlas_version_id
    AND active.id = execution.id
);

CREATE TABLE paper_atlas_task23_producer_receipts_v20 (
  source_atlas_version_id TEXT NOT NULL,
  id TEXT NOT NULL,
  atlas_id TEXT NOT NULL,
  output_kind TEXT NOT NULL,
  canonical_payload_sha256 TEXT NOT NULL,
  receipt_json TEXT NOT NULL,
  receipt_sha256 TEXT NOT NULL,
  signature_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  execution_record_id TEXT NOT NULL,
  execution_record_sha256 TEXT NOT NULL,
  canonical_source_root_sha256 TEXT NOT NULL,
  PRIMARY KEY (source_atlas_version_id, id),
  UNIQUE (
    atlas_id,
    source_atlas_version_id,
    output_kind,
    canonical_payload_sha256
  ),
  FOREIGN KEY (atlas_id, source_atlas_version_id)
    REFERENCES paper_atlas_versions(atlas_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (source_atlas_version_id, execution_record_id)
    REFERENCES paper_atlas_task23_execution_records_v20(
      source_atlas_version_id,
      id
    ) ON DELETE RESTRICT
);

INSERT INTO paper_atlas_task23_producer_receipts_v20
  (source_atlas_version_id, id, atlas_id, output_kind,
   canonical_payload_sha256, receipt_json, receipt_sha256,
   signature_sha256, created_at, execution_record_id,
   execution_record_sha256, canonical_source_root_sha256)
SELECT
  execution.source_atlas_version_id,
  receipt.id,
  receipt.atlas_id,
  receipt.output_kind,
  receipt.canonical_payload_sha256,
  receipt.receipt_json,
  receipt.receipt_sha256,
  receipt.signature_sha256,
  receipt.created_at,
  receipt.execution_record_id,
  receipt.execution_record_sha256,
  receipt.canonical_source_root_sha256
FROM paper_atlas_task23_producer_receipts AS receipt
JOIN paper_atlas_task23_execution_records_v20 AS execution
  ON execution.id = receipt.execution_record_id
 AND execution.atlas_id = receipt.atlas_id
 AND execution.output_kind = receipt.output_kind
 AND execution.status = 'completed'
 AND execution.record_sha256 = receipt.execution_record_sha256
WHERE receipt.execution_record_id IS NOT NULL
  AND receipt.execution_record_sha256 IS NOT NULL
  AND receipt.canonical_source_root_sha256 IS NOT NULL;

INSERT INTO paper_atlas_task23_persistence_archive
  (archive_id, source_table, legacy_id, archive_reason, atlas_id,
   source_atlas_version_id, output_kind, canonical_payload_sha256,
   receipt_json, receipt_sha256, signature_sha256, execution_record_id,
   execution_record_sha256, canonical_source_root_sha256, created_at,
   archived_at)
SELECT
  'receipt:' || receipt.id,
  'paper_atlas_task23_producer_receipts',
  receipt.id,
  CASE
    WHEN receipt.execution_record_id IS NULL
      THEN 'missing_execution_record_binding'
    WHEN execution.id IS NULL
      THEN 'invalid_execution_record_binding'
    WHEN execution.atlas_id <> receipt.atlas_id
      OR execution.output_kind <> receipt.output_kind
      THEN 'execution_scope_mismatch'
    WHEN receipt.execution_record_sha256 IS NULL
      OR execution.record_sha256 <> receipt.execution_record_sha256
      THEN 'execution_hash_mismatch'
    ELSE 'missing_canonical_source_root'
  END,
  receipt.atlas_id,
  execution.source_atlas_version_id,
  receipt.output_kind,
  receipt.canonical_payload_sha256,
  receipt.receipt_json,
  receipt.receipt_sha256,
  receipt.signature_sha256,
  receipt.execution_record_id,
  receipt.execution_record_sha256,
  receipt.canonical_source_root_sha256,
  receipt.created_at,
  CURRENT_TIMESTAMP
FROM paper_atlas_task23_producer_receipts AS receipt
LEFT JOIN paper_atlas_task23_execution_records AS execution
  ON execution.id = receipt.execution_record_id
WHERE NOT EXISTS (
  SELECT 1
  FROM paper_atlas_task23_producer_receipts_v20 AS active
  WHERE active.id = receipt.id
);

CREATE TABLE paper_atlas_analysis_outputs_v20 (
  source_atlas_version_id TEXT NOT NULL,
  id TEXT NOT NULL,
  atlas_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL
    REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  focal_paper_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  output_kind TEXT NOT NULL,
  status TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  authority_issuer_id TEXT NOT NULL,
  authority_attestation_sha256 TEXT NOT NULL,
  identity_authority_receipt_sha256 TEXT NOT NULL,
  producer_receipt_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (source_atlas_version_id, id),
  UNIQUE (
    atlas_id,
    source_atlas_version_id,
    output_kind,
    payload_sha256
  ),
  FOREIGN KEY (atlas_id, source_atlas_version_id)
    REFERENCES paper_atlas_versions(atlas_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (source_atlas_version_id, producer_receipt_id)
    REFERENCES paper_atlas_task23_producer_receipts_v20(
      source_atlas_version_id,
      id
    ) ON DELETE RESTRICT
);

INSERT INTO paper_atlas_analysis_outputs_v20
  (source_atlas_version_id, id, atlas_id, dossier_id, focal_paper_id,
   privacy_scope, output_kind, status, payload_json, payload_sha256,
   authority_issuer_id, authority_attestation_sha256,
   identity_authority_receipt_sha256, producer_receipt_id, created_at)
SELECT
  output.source_atlas_version_id,
  output.id,
  output.atlas_id,
  output.dossier_id,
  output.focal_paper_id,
  output.privacy_scope,
  output.output_kind,
  output.status,
  output.payload_json,
  output.payload_sha256,
  output.authority_issuer_id,
  output.authority_attestation_sha256,
  output.identity_authority_receipt_sha256,
  output.producer_receipt_id,
  output.created_at
FROM paper_atlas_analysis_outputs AS output
JOIN paper_atlas_task23_producer_receipts_v20 AS receipt
  ON receipt.source_atlas_version_id = output.source_atlas_version_id
 AND receipt.id = output.producer_receipt_id
 AND receipt.atlas_id = output.atlas_id
 AND receipt.output_kind = output.output_kind
 AND receipt.canonical_payload_sha256 = output.payload_sha256
WHERE output.source_atlas_version_id IS NOT NULL
  AND output.producer_receipt_id IS NOT NULL
  AND output.identity_authority_receipt_sha256 IS NOT NULL;

INSERT INTO paper_atlas_task23_persistence_archive
  (archive_id, source_table, legacy_id, archive_reason, atlas_id,
   source_atlas_version_id, dossier_id, focal_paper_id, privacy_scope,
   output_kind, status, payload_json, payload_sha256,
   authority_issuer_id, authority_attestation_sha256,
   identity_authority_receipt_sha256, producer_receipt_id, created_at,
   archived_at)
SELECT
  'output:' || output.id,
  'paper_atlas_analysis_outputs',
  output.id,
  CASE
    WHEN output.source_atlas_version_id IS NULL
      THEN 'missing_source_atlas_version'
    WHEN version.id IS NULL
      THEN 'invalid_source_atlas_version'
    WHEN output.producer_receipt_id IS NULL
      THEN 'missing_producer_receipt_binding'
    WHEN receipt.id IS NULL
      THEN 'invalid_producer_receipt_binding'
    WHEN receipt.atlas_id <> output.atlas_id
      OR receipt.output_kind <> output.output_kind
      OR receipt.canonical_payload_sha256 <> output.payload_sha256
      THEN 'producer_receipt_scope_mismatch'
    ELSE 'missing_identity_authority_binding'
  END,
  output.atlas_id,
  output.source_atlas_version_id,
  output.dossier_id,
  output.focal_paper_id,
  output.privacy_scope,
  output.output_kind,
  output.status,
  output.payload_json,
  output.payload_sha256,
  output.authority_issuer_id,
  output.authority_attestation_sha256,
  output.identity_authority_receipt_sha256,
  output.producer_receipt_id,
  output.created_at,
  CURRENT_TIMESTAMP
FROM paper_atlas_analysis_outputs AS output
LEFT JOIN paper_atlas_versions AS version
  ON version.id = output.source_atlas_version_id
 AND version.atlas_id = output.atlas_id
LEFT JOIN paper_atlas_task23_producer_receipts_v20 AS receipt
  ON receipt.source_atlas_version_id = output.source_atlas_version_id
 AND receipt.id = output.producer_receipt_id
WHERE NOT EXISTS (
  SELECT 1
  FROM paper_atlas_analysis_outputs_v20 AS active
  WHERE active.source_atlas_version_id =
          output.source_atlas_version_id
    AND active.id = output.id
);

DROP TABLE paper_atlas_analysis_outputs;
DROP TABLE paper_atlas_task23_producer_receipts;
DROP TABLE paper_atlas_task23_execution_records;

ALTER TABLE paper_atlas_task23_execution_records_v20
  RENAME TO paper_atlas_task23_execution_records;
ALTER TABLE paper_atlas_task23_producer_receipts_v20
  RENAME TO paper_atlas_task23_producer_receipts;
ALTER TABLE paper_atlas_analysis_outputs_v20
  RENAME TO paper_atlas_analysis_outputs;

CREATE INDEX idx_paper_atlas_task23_execution_scope
  ON paper_atlas_task23_execution_records(
    atlas_id,
    source_atlas_version_id,
    output_kind,
    status
  );
CREATE INDEX idx_paper_atlas_task23_execution_id
  ON paper_atlas_task23_execution_records(id);
CREATE INDEX idx_paper_atlas_task23_receipts_scope
  ON paper_atlas_task23_producer_receipts(
    atlas_id,
    source_atlas_version_id,
    output_kind
  );
CREATE INDEX idx_paper_atlas_task23_receipt_execution
  ON paper_atlas_task23_producer_receipts(
    source_atlas_version_id,
    execution_record_id
  );
CREATE INDEX idx_paper_atlas_task23_receipt_id
  ON paper_atlas_task23_producer_receipts(id);
CREATE INDEX idx_paper_atlas_outputs_focal
  ON paper_atlas_analysis_outputs(
    dossier_id,
    focal_paper_id,
    output_kind,
    created_at
  );
CREATE INDEX idx_paper_atlas_outputs_receipt
  ON paper_atlas_analysis_outputs(
    source_atlas_version_id,
    producer_receipt_id
  );
CREATE INDEX idx_paper_atlas_outputs_id
  ON paper_atlas_analysis_outputs(id);
