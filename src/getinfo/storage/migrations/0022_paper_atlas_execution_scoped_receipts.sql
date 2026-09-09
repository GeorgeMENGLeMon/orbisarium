CREATE TABLE paper_atlas_task23_producer_receipts_v22 (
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
  UNIQUE (source_atlas_version_id, execution_record_id),
  FOREIGN KEY (atlas_id, source_atlas_version_id)
    REFERENCES paper_atlas_versions(atlas_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (source_atlas_version_id, execution_record_id)
    REFERENCES paper_atlas_task23_execution_records(
      source_atlas_version_id,
      id
    ) ON DELETE RESTRICT
);

INSERT INTO paper_atlas_task23_producer_receipts_v22
  (source_atlas_version_id, id, atlas_id, output_kind,
   canonical_payload_sha256, receipt_json, receipt_sha256,
   signature_sha256, created_at, execution_record_id,
   execution_record_sha256, canonical_source_root_sha256)
SELECT
  source_atlas_version_id,
  id,
  atlas_id,
  output_kind,
  canonical_payload_sha256,
  receipt_json,
  receipt_sha256,
  signature_sha256,
  created_at,
  execution_record_id,
  execution_record_sha256,
  canonical_source_root_sha256
FROM paper_atlas_task23_producer_receipts;

CREATE TABLE paper_atlas_analysis_outputs_v22 (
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
    REFERENCES paper_atlas_task23_producer_receipts_v22(
      source_atlas_version_id,
      id
    ) ON DELETE RESTRICT
);

INSERT INTO paper_atlas_analysis_outputs_v22
  (source_atlas_version_id, id, atlas_id, dossier_id, focal_paper_id,
   privacy_scope, output_kind, status, payload_json, payload_sha256,
   authority_issuer_id, authority_attestation_sha256,
   identity_authority_receipt_sha256, producer_receipt_id, created_at)
SELECT
  source_atlas_version_id,
  id,
  atlas_id,
  dossier_id,
  focal_paper_id,
  privacy_scope,
  output_kind,
  status,
  payload_json,
  payload_sha256,
  authority_issuer_id,
  authority_attestation_sha256,
  identity_authority_receipt_sha256,
  producer_receipt_id,
  created_at
FROM paper_atlas_analysis_outputs;

DROP TABLE paper_atlas_analysis_outputs;
DROP TABLE paper_atlas_task23_producer_receipts;

ALTER TABLE paper_atlas_task23_producer_receipts_v22
  RENAME TO paper_atlas_task23_producer_receipts;
ALTER TABLE paper_atlas_analysis_outputs_v22
  RENAME TO paper_atlas_analysis_outputs;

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
