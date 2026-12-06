ALTER TABLE foresight_operations
  ADD COLUMN result_sha256 TEXT;

ALTER TABLE foresight_operations
  ADD COLUMN result_hmac_sha256 TEXT;

ALTER TABLE foresight_operations
  ADD COLUMN completed_at TEXT;

ALTER TABLE foresight_resolution_outbox
  ADD COLUMN event_payload_sha256 TEXT;

ALTER TABLE foresight_resolution_outbox
  ADD COLUMN outbox_hmac_sha256 TEXT;
