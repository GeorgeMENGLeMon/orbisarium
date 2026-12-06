CREATE TABLE IF NOT EXISTS paper_atlases (
  id TEXT PRIMARY KEY,
  dossier_id TEXT NOT NULL REFERENCES research_dossiers(id) ON DELETE RESTRICT,
  focal_paper_id TEXT NOT NULL,
  privacy_scope TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_nodes (
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  id TEXT NOT NULL,
  node_type TEXT NOT NULL,
  claim_type TEXT NOT NULL,
  confidence REAL NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  discovery_method TEXT NOT NULL,
  entity_id TEXT,
  document_id TEXT,
  version INTEGER NOT NULL,
  raw_json TEXT NOT NULL,
  PRIMARY KEY (atlas_id, id)
);

CREATE TABLE IF NOT EXISTS paper_edges (
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  target_id TEXT NOT NULL,
  relation TEXT NOT NULL,
  claim_type TEXT NOT NULL,
  confidence REAL NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  discovery_method TEXT NOT NULL,
  version INTEGER NOT NULL,
  raw_json TEXT NOT NULL,
  PRIMARY KEY (atlas_id, id),
  UNIQUE (atlas_id, source_id, target_id, relation, discovery_method),
  FOREIGN KEY (atlas_id, source_id)
    REFERENCES paper_nodes(atlas_id, id) ON DELETE RESTRICT,
  FOREIGN KEY (atlas_id, target_id)
    REFERENCES paper_nodes(atlas_id, id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS paper_atlas_versions (
  id TEXT PRIMARY KEY,
  atlas_id TEXT NOT NULL REFERENCES paper_atlases(id) ON DELETE RESTRICT,
  version INTEGER NOT NULL,
  schema_version INTEGER NOT NULL,
  payload_json TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (atlas_id, version),
  UNIQUE (atlas_id, payload_sha256)
);

CREATE INDEX IF NOT EXISTS idx_paper_atlases_dossier_focal
  ON paper_atlases(dossier_id, focal_paper_id);
CREATE INDEX IF NOT EXISTS idx_paper_nodes_atlas_type
  ON paper_nodes(atlas_id, node_type, claim_type);
CREATE INDEX IF NOT EXISTS idx_paper_nodes_entity
  ON paper_nodes(entity_id, atlas_id);
CREATE INDEX IF NOT EXISTS idx_paper_nodes_document
  ON paper_nodes(document_id, atlas_id);
CREATE INDEX IF NOT EXISTS idx_paper_edges_atlas_source
  ON paper_edges(atlas_id, source_id);
CREATE INDEX IF NOT EXISTS idx_paper_edges_atlas_target
  ON paper_edges(atlas_id, target_id);
CREATE INDEX IF NOT EXISTS idx_paper_edges_atlas_relation
  ON paper_edges(atlas_id, relation, claim_type);
CREATE INDEX IF NOT EXISTS idx_paper_atlas_versions_created
  ON paper_atlas_versions(atlas_id, created_at);
