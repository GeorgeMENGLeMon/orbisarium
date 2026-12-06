CREATE TABLE IF NOT EXISTS paper_atlas_generated_assets (
  asset_id TEXT PRIMARY KEY,
  first_generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_atlas_generated_asset_producers (
  asset_id TEXT NOT NULL
    REFERENCES paper_atlas_generated_assets(asset_id) ON DELETE RESTRICT,
  producer_sha256 TEXT NOT NULL,
  atlas_id TEXT NOT NULL,
  dossier_id TEXT NOT NULL,
  asset_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (asset_id, producer_sha256)
);

CREATE TABLE IF NOT EXISTS paper_atlas_generated_asset_versions (
  atlas_id TEXT NOT NULL,
  atlas_version INTEGER NOT NULL CHECK (atlas_version >= 1),
  asset_id TEXT NOT NULL,
  producer_sha256 TEXT NOT NULL,
  PRIMARY KEY (atlas_id, atlas_version, asset_id),
  FOREIGN KEY (atlas_id, atlas_version)
    REFERENCES paper_atlas_versions(atlas_id, version) ON DELETE RESTRICT,
  FOREIGN KEY (asset_id, producer_sha256)
    REFERENCES paper_atlas_generated_asset_producers(
      asset_id,
      producer_sha256
    ) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS paper_atlas_generated_asset_progress (
  atlas_id TEXT PRIMARY KEY
    REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  last_processed_version INTEGER NOT NULL
    CHECK (last_processed_version >= 0),
  projected_version_count INTEGER NOT NULL
    CHECK (projected_version_count >= 0),
  projected_asset_count INTEGER NOT NULL
    CHECK (projected_asset_count >= 0),
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_paper_atlas_generated_producers_atlas
  ON paper_atlas_generated_asset_producers(atlas_id, asset_id);
CREATE INDEX IF NOT EXISTS idx_paper_atlas_generated_versions_asset
  ON paper_atlas_generated_asset_versions(asset_id, atlas_id, atlas_version);
CREATE INDEX IF NOT EXISTS idx_paper_atlas_generated_progress_version
  ON paper_atlas_generated_asset_progress(last_processed_version, atlas_id);
