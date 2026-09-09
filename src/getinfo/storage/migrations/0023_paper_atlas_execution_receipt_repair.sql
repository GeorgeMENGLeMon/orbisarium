UPDATE paper_atlas_task23_execution_records AS execution
SET
  status = 'failed',
  record_json = NULL,
  record_sha256 = NULL,
  signature_sha256 = NULL,
  error_type = 'MigrationMissingExecutionReceipt'
WHERE execution.status = 'completed'
  AND NOT EXISTS (
    SELECT 1
    FROM paper_atlas_task23_producer_receipts AS receipt
    WHERE receipt.source_atlas_version_id
          = execution.source_atlas_version_id
      AND receipt.execution_record_id = execution.id
  );
