CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  type TEXT,
  platform TEXT,
  status TEXT NOT NULL,
  tier INTEGER,
  parent_person_id TEXT,
  collector TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_health (
  source_id TEXT PRIMARY KEY,
  success_count INTEGER NOT NULL DEFAULT 0,
  failure_count INTEGER NOT NULL DEFAULT 0,
  last_status TEXT,
  last_run_id TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  priority TEXT,
  status TEXT NOT NULL,
  trust_score INTEGER,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person_channels (
  id TEXT PRIMARY KEY,
  parent_person_id TEXT NOT NULL,
  platform TEXT NOT NULL,
  handle TEXT,
  url TEXT,
  verification_status TEXT NOT NULL DEFAULT 'needs_url_check',
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person_edges (
  id TEXT PRIMARY KEY,
  from_person_id TEXT NOT NULL,
  to_person_id TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  evidence TEXT,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entities (
  id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL,
  display_name TEXT NOT NULL,
  canonical_url TEXT,
  status TEXT NOT NULL DEFAULT 'candidate',
  priority TEXT,
  trust_score INTEGER,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_aliases (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,
  alias TEXT NOT NULL,
  alias_type TEXT,
  source_id TEXT,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  UNIQUE(entity_id, alias)
);

CREATE TABLE IF NOT EXISTS entity_channels (
  id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,
  platform TEXT NOT NULL,
  channel_type TEXT NOT NULL,
  url TEXT,
  handle TEXT,
  collector TEXT,
  status TEXT NOT NULL DEFAULT 'candidate',
  verification_status TEXT NOT NULL DEFAULT 'needs_url_check',
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_edges (
  id TEXT PRIMARY KEY,
  from_entity_id TEXT NOT NULL,
  to_entity_id TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  evidence_url TEXT,
  evidence_event_id TEXT,
  raw_json TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  UNIQUE(from_entity_id, to_entity_id, edge_type)
);

CREATE TABLE IF NOT EXISTS raw_events (
  id TEXT PRIMARY KEY,
  source_id TEXT,
  url TEXT,
  title TEXT,
  fetched_at TEXT NOT NULL,
  provenance_json TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  raw_event_id TEXT,
  artifact_type TEXT NOT NULL,
  uri TEXT NOT NULL,
  content_sha256 TEXT,
  media_type TEXT,
  size_bytes INTEGER,
  created_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
  id TEXT PRIMARY KEY,
  owner_type TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  media_type TEXT NOT NULL,
  source_url TEXT,
  storage_path TEXT,
  storage_url TEXT,
  width INTEGER,
  height INTEGER,
  mime_type TEXT,
  alt_text TEXT,
  caption TEXT,
  license_status TEXT NOT NULL DEFAULT 'private_review_required',
  extraction_method TEXT NOT NULL,
  content_sha256 TEXT,
  created_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_media_assets_owner ON media_assets(owner_type, owner_id);
CREATE INDEX IF NOT EXISTS idx_media_assets_hash ON media_assets(content_sha256);

CREATE TABLE IF NOT EXISTS personal_feed_snapshots (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  platform TEXT NOT NULL,
  feed_url TEXT NOT NULL,
  snapshot_kind TEXT NOT NULL,
  privacy_level TEXT NOT NULL DEFAULT 'private_personalized',
  publishable INTEGER NOT NULL DEFAULT 0,
  captured_at TEXT NOT NULL,
  item_count INTEGER NOT NULL DEFAULT 0,
  artifact_id TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS personal_feed_items (
  id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  item_url TEXT,
  title TEXT,
  author_name TEXT,
  excerpt TEXT,
  collected_at TEXT,
  item_status TEXT NOT NULL DEFAULT 'candidate',
  judgment TEXT,
  privacy_level TEXT NOT NULL DEFAULT 'private_personalized',
  publishable INTEGER NOT NULL DEFAULT 0,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_personal_feed_snapshots_source ON personal_feed_snapshots(source_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_personal_feed_items_snapshot ON personal_feed_items(snapshot_id, item_status);
CREATE INDEX IF NOT EXISTS idx_personal_feed_items_url ON personal_feed_items(item_url);

CREATE TABLE IF NOT EXISTS personal_feed_item_details (
  feed_item_id TEXT PRIMARY KEY,
  detail_status TEXT NOT NULL,
  fetch_method TEXT NOT NULL,
  canonical_url TEXT,
  raw_event_id TEXT,
  normalized_event_id TEXT,
  content_artifact_id TEXT,
  raw_artifact_id TEXT,
  screenshot_artifact_id TEXT,
  text_length INTEGER NOT NULL DEFAULT 0,
  image_count INTEGER NOT NULL DEFAULT 0,
  outbound_link_count INTEGER NOT NULL DEFAULT 0,
  last_fetched_at TEXT,
  error_message TEXT,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_personal_feed_item_details_status ON personal_feed_item_details(detail_status, last_fetched_at);

CREATE TABLE IF NOT EXISTS normalized_events (
  id TEXT PRIMARY KEY,
  raw_event_id TEXT,
  canonical_url TEXT,
  fingerprint TEXT,
  normalized_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_documents (
  id TEXT PRIMARY KEY,
  normalized_event_id TEXT,
  raw_event_id TEXT,
  source_url TEXT NOT NULL,
  title TEXT,
  source_type TEXT,
  privacy_scope TEXT NOT NULL DEFAULT 'public',
  license_status TEXT NOT NULL DEFAULT 'private_review_required',
  extraction_method TEXT NOT NULL,
  original_artifact_id TEXT,
  original_path TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS document_blocks (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  block_index INTEGER NOT NULL,
  block_type TEXT NOT NULL,
  text TEXT NOT NULL,
  char_count INTEGER NOT NULL DEFAULT 0,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(document_id, block_index)
);

CREATE TABLE IF NOT EXISTS document_chunks (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  chunk_index INTEGER NOT NULL,
  block_ids_json TEXT NOT NULL,
  text TEXT NOT NULL,
  char_count INTEGER NOT NULL DEFAULT 0,
  content_hash TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(document_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS evidence_spans (
  id TEXT PRIMARY KEY,
  document_id TEXT NOT NULL,
  chunk_id TEXT,
  block_id TEXT,
  normalized_event_id TEXT,
  claim_type TEXT NOT NULL,
  claim_text TEXT NOT NULL,
  quote_text TEXT,
  confidence REAL NOT NULL DEFAULT 0,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_entities (
  event_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  role TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  evidence TEXT,
  PRIMARY KEY(event_id, entity_id, role)
);

CREATE TABLE IF NOT EXISTS signal_events (
  id TEXT PRIMARY KEY,
  normalized_event_id TEXT,
  branch TEXT,
  score REAL,
  signal_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS candidate_items (
  id TEXT PRIMARY KEY,
  candidate_type TEXT NOT NULL,
  ref_type TEXT NOT NULL,
  ref_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL,
  priority TEXT,
  evidence_json TEXT NOT NULL,
  evidence_count INTEGER NOT NULL DEFAULT 1,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signal_scores (
  id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  run_id TEXT,
  algorithm_version TEXT NOT NULL,
  features_json TEXT NOT NULL,
  final_score REAL NOT NULL,
  noise_penalty REAL NOT NULL DEFAULT 0,
  llm_adjustment REAL NOT NULL DEFAULT 0,
  llm_review_json TEXT,
  explanation TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_feedback (
  id TEXT PRIMARY KEY,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  feedback_type TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 1,
  note TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publications (
  id TEXT PRIMARY KEY,
  entity_id TEXT,
  title TEXT NOT NULL,
  canonical_url TEXT,
  pdf_url TEXT,
  venue TEXT,
  published_at TEXT,
  doi TEXT,
  arxiv_id TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  entity_id TEXT,
  name TEXT NOT NULL,
  repo_url TEXT,
  homepage_url TEXT,
  license TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS organizations (
  id TEXT PRIMARY KEY,
  entity_id TEXT,
  name TEXT NOT NULL,
  org_type TEXT,
  website_url TEXT,
  country TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS labs (
  id TEXT PRIMARY KEY,
  entity_id TEXT,
  parent_org_entity_id TEXT,
  name TEXT NOT NULL,
  website_url TEXT,
  research_areas_json TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  contract_id TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  artifact_dir TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_reports (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  status TEXT NOT NULL,
  report_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_products (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  product_type TEXT NOT NULL,
  audience TEXT NOT NULL,
  cadence TEXT NOT NULL,
  default_formats TEXT NOT NULL,
  publish_policy TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_outputs (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  product_id TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  markdown_artifact_id TEXT,
  html_artifact_id TEXT,
  source_event_ids_json TEXT NOT NULL,
  target_channels_json TEXT NOT NULL,
  quality_report_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS studyos_exports (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  report_output_id TEXT,
  product_id TEXT NOT NULL,
  export_kind TEXT NOT NULL,
  status TEXT NOT NULL,
  source_path TEXT,
  target_path TEXT NOT NULL,
  privacy_scope TEXT NOT NULL DEFAULT 'private',
  evidence_ids_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_studyos_exports_run ON studyos_exports(run_id, status);
CREATE INDEX IF NOT EXISTS idx_studyos_exports_report ON studyos_exports(report_output_id);

CREATE TABLE IF NOT EXISTS publication_queue (
  id TEXT PRIMARY KEY,
  report_output_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  status TEXT NOT NULL,
  review_required INTEGER NOT NULL DEFAULT 1,
  scheduled_for TEXT,
  published_at TEXT,
  external_url TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_paths (
  id TEXT PRIMARY KEY,
  report_output_id TEXT,
  title TEXT NOT NULL,
  level TEXT,
  topic_entities_json TEXT NOT NULL,
  prerequisites_json TEXT NOT NULL,
  milestones_json TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_topics (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  priority TEXT,
  main_window_days INTEGER NOT NULL DEFAULT 30,
  deep_window_days INTEGER NOT NULL DEFAULT 90,
  extended_window_days INTEGER NOT NULL DEFAULT 150,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topic_evidence (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  evidence_type TEXT NOT NULL,
  ref_id TEXT NOT NULL,
  source_id TEXT,
  evidence_url TEXT,
  strength REAL NOT NULL DEFAULT 0,
  layer TEXT NOT NULL DEFAULT 'fact',
  privacy_level TEXT NOT NULL DEFAULT 'public',
  observed_at TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(topic_id, evidence_type, ref_id)
);

CREATE TABLE IF NOT EXISTS topic_timeline (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  event_date TEXT NOT NULL,
  title TEXT NOT NULL,
  ref_id TEXT,
  source_url TEXT,
  layer TEXT NOT NULL DEFAULT 'fact',
  importance REAL NOT NULL DEFAULT 0,
  raw_json TEXT NOT NULL,
  UNIQUE(topic_id, event_date, title, ref_id)
);

CREATE TABLE IF NOT EXISTS information_neurons (
  id TEXT PRIMARY KEY,
  neuron_type TEXT NOT NULL,
  ref_id TEXT NOT NULL,
  title TEXT NOT NULL,
  activation_score REAL NOT NULL DEFAULT 0,
  state TEXT NOT NULL,
  input_count INTEGER NOT NULL DEFAULT 0,
  output_count INTEGER NOT NULL DEFAULT 0,
  catalyst_count INTEGER NOT NULL DEFAULT 0,
  refractory_score REAL NOT NULL DEFAULT 0,
  neuron_json TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(neuron_type, ref_id)
);

CREATE TABLE IF NOT EXISTS information_synapses (
  id TEXT PRIMARY KEY,
  from_neuron_id TEXT NOT NULL,
  to_neuron_id TEXT NOT NULL,
  synapse_type TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 0,
  evidence_ref_type TEXT,
  evidence_ref_id TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(from_neuron_id, to_neuron_id, synapse_type, evidence_ref_type, evidence_ref_id)
);

CREATE TABLE IF NOT EXISTS analysis_runs (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  contract_id TEXT,
  status TEXT NOT NULL,
  selected_topics_json TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_rounds (
  id TEXT PRIMARY KEY,
  analysis_run_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  lane_id TEXT NOT NULL,
  round_index INTEGER NOT NULL,
  status TEXT NOT NULL,
  artifact_id TEXT,
  summary TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(analysis_run_id, topic_id, lane_id, round_index)
);

CREATE TABLE IF NOT EXISTS analysis_findings (
  id TEXT PRIMARY KEY,
  analysis_run_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  finding_type TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  source_event_ids_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_artifacts (
  id TEXT PRIMARY KEY,
  analysis_run_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  status TEXT NOT NULL,
  artifact_json TEXT NOT NULL,
  quality_json TEXT NOT NULL,
  source_event_ids_json TEXT NOT NULL,
  artifact_path TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(analysis_run_id, topic_id)
);

CREATE TABLE IF NOT EXISTS research_hypotheses (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  title TEXT NOT NULL,
  layer TEXT NOT NULL DEFAULT 'inference',
  status TEXT NOT NULL DEFAULT 'candidate',
  confidence REAL NOT NULL DEFAULT 0,
  evidence_ids_json TEXT NOT NULL,
  hypothesis_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(topic_id, title)
);

CREATE TABLE IF NOT EXISTS research_ideas (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  run_id TEXT,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate',
  innovation_score REAL NOT NULL DEFAULT 0,
  evidence_ids_json TEXT NOT NULL,
  idea_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(topic_id, title)
);

CREATE TABLE IF NOT EXISTS experiment_blueprints (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  research_idea_id TEXT,
  tier TEXT NOT NULL,
  experiment_type TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate',
  dataset TEXT,
  code_plan TEXT,
  compute_estimate TEXT,
  evaluation_metric TEXT,
  falsification_criteria TEXT,
  blueprint_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(topic_id, tier, title)
);

CREATE TABLE IF NOT EXISTS method_patterns (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  topic_id TEXT,
  status TEXT NOT NULL DEFAULT 'candidate',
  pattern_type TEXT NOT NULL,
  reusable_in_json TEXT NOT NULL,
  pattern_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(name, topic_id)
);

CREATE TABLE IF NOT EXISTS idea_edges (
  id TEXT PRIMARY KEY,
  from_idea_id TEXT NOT NULL,
  to_ref_type TEXT NOT NULL,
  to_ref_id TEXT NOT NULL,
  edge_type TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  evidence_ids_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(from_idea_id, to_ref_type, to_ref_id, edge_type)
);

CREATE TABLE IF NOT EXISTS expert_corpus_documents (
  id TEXT PRIMARY KEY,
  lens_id TEXT NOT NULL,
  source_person_id TEXT NOT NULL,
  source_id TEXT,
  source_url TEXT,
  document_type TEXT NOT NULL,
  trust_tier TEXT NOT NULL,
  title TEXT NOT NULL,
  abstract_or_summary TEXT NOT NULL,
  text_chunk_ref TEXT,
  citation_metadata_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(lens_id, source_id, source_url, document_type)
);

CREATE TABLE IF NOT EXISTS expert_idea_signatures (
  id TEXT PRIMARY KEY,
  lens_id TEXT NOT NULL,
  source_person_id TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  long_term_problem TEXT NOT NULL,
  method_pattern TEXT NOT NULL,
  evaluation_preference TEXT,
  favored_failure_mode TEXT,
  anti_pattern TEXT,
  transfer_pattern TEXT,
  signature_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(lens_id, method_pattern, transfer_pattern)
);

CREATE TABLE IF NOT EXISTS exploration_tasks (
  id TEXT PRIMARY KEY,
  topic_id TEXT NOT NULL,
  parent_hypothesis_id TEXT,
  task_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate',
  priority TEXT,
  privacy_scope TEXT NOT NULL DEFAULT 'public',
  query TEXT NOT NULL,
  rationale TEXT NOT NULL,
  task_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(topic_id, task_type, query)
);

CREATE TABLE IF NOT EXISTS exploration_runs (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  status TEXT NOT NULL,
  source_mode TEXT NOT NULL,
  result_raw_event_id TEXT,
  result_normalized_event_id TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  raw_json TEXT NOT NULL,
  UNIQUE(run_id, task_id)
);

CREATE TABLE IF NOT EXISTS experiment_runs (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  analysis_artifact_id TEXT,
  topic_id TEXT NOT NULL,
  status TEXT NOT NULL,
  experiment_type TEXT NOT NULL,
  title TEXT NOT NULL,
  plan_json TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  raw_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_artifacts (
  id TEXT PRIMARY KEY,
  experiment_run_id TEXT NOT NULL,
  artifact_type TEXT NOT NULL,
  uri TEXT NOT NULL,
  content_sha256 TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS result_evaluations (
  id TEXT PRIMARY KEY,
  experiment_run_id TEXT NOT NULL,
  status TEXT NOT NULL,
  metric_json TEXT NOT NULL,
  finding TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_decisions (
  id TEXT PRIMARY KEY,
  experiment_run_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  decision_type TEXT NOT NULL,
  status TEXT NOT NULL,
  metric_json TEXT NOT NULL,
  rationale TEXT NOT NULL,
  proposal_uri TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(experiment_run_id)
);

CREATE TABLE IF NOT EXISTS autoresearch_metric_observations (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  metric_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  scope_type TEXT NOT NULL DEFAULT 'global',
  scope_id TEXT NOT NULL DEFAULT 'global',
  value REAL NOT NULL,
  direction TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  UNIQUE(run_id, metric_id, scope_type, scope_id)
);

CREATE TABLE IF NOT EXISTS autoresearch_baselines (
  id TEXT PRIMARY KEY,
  metric_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  scope_type TEXT NOT NULL DEFAULT 'global',
  scope_id TEXT NOT NULL DEFAULT 'global',
  baseline_value REAL NOT NULL,
  sample_count INTEGER NOT NULL DEFAULT 1,
  window_started_at TEXT,
  window_ended_at TEXT,
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(metric_id, scope_type, scope_id)
);

CREATE TABLE IF NOT EXISTS recommended_autoresearch_tasks (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  objective TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate',
  metric_id TEXT NOT NULL,
  baseline_id TEXT,
  mutation_type TEXT NOT NULL,
  risk_level TEXT NOT NULL DEFAULT 'low',
  expected_value REAL NOT NULL DEFAULT 0,
  estimated_cost TEXT,
  required_acceptance_json TEXT NOT NULL,
  task_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(domain, metric_id, objective)
);

CREATE TABLE IF NOT EXISTS autoresearch_mutation_proposals (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  mutation_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'proposal',
  proposal_uri TEXT,
  proposal_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(task_id, mutation_type)
);

CREATE TABLE IF NOT EXISTS autoresearch_patch_plans (
  id TEXT PRIMARY KEY,
  proposal_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'proposal',
  plan_uri TEXT,
  markdown_uri TEXT,
  plan_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(proposal_id)
);

CREATE TABLE IF NOT EXISTS autoresearch_patch_bundles (
  id TEXT PRIMARY KEY,
  patch_plan_id TEXT NOT NULL,
  proposal_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'proposal',
  bundle_uri TEXT,
  markdown_uri TEXT,
  bundle_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(patch_plan_id)
);

CREATE TABLE IF NOT EXISTS autoresearch_patch_executions (
  id TEXT PRIMARY KEY,
  patch_bundle_id TEXT NOT NULL,
  patch_plan_id TEXT NOT NULL,
  proposal_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  execution_mode TEXT NOT NULL,
  execution_uri TEXT,
  markdown_uri TEXT,
  trace_uri TEXT,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT,
  UNIQUE(patch_bundle_id, execution_mode)
);

CREATE TABLE IF NOT EXISTS autoresearch_candidate_patch_runs (
  id TEXT PRIMARY KEY,
  execution_id TEXT NOT NULL,
  patch_bundle_id TEXT NOT NULL,
  patch_plan_id TEXT NOT NULL,
  proposal_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'prepared',
  candidate_branch TEXT,
  workspace_uri TEXT,
  artifact_uri TEXT,
  markdown_uri TEXT,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS autoresearch_candidate_patch_evaluations (
  id TEXT PRIMARY KEY,
  candidate_patch_run_id TEXT NOT NULL,
  execution_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  metric_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'awaiting_candidate_patch',
  direction TEXT,
  baseline_value REAL,
  before_value REAL,
  after_value REAL,
  delta REAL,
  decision TEXT NOT NULL DEFAULT 'needs_after_metric',
  evaluation_uri TEXT,
  markdown_uri TEXT,
  evaluation_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(candidate_patch_run_id)
);

CREATE TABLE IF NOT EXISTS autoresearch_candidate_patch_execution_results (
  id TEXT PRIMARY KEY,
  candidate_patch_run_id TEXT NOT NULL,
  execution_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  domain TEXT NOT NULL,
  status TEXT NOT NULL,
  execution_mode TEXT NOT NULL,
  workspace_uri TEXT,
  result_uri TEXT,
  markdown_uri TEXT,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT,
  UNIQUE(candidate_patch_run_id, execution_mode)
);

CREATE TABLE IF NOT EXISTS forecast_items (
  id TEXT PRIMARY KEY,
  analysis_run_id TEXT,
  topic_id TEXT NOT NULL,
  title TEXT NOT NULL,
  forecast_text TEXT NOT NULL,
  trigger_conditions_json TEXT NOT NULL,
  horizon TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'watching',
  raw_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_institute_cycles (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  cycle_type TEXT NOT NULL,
  status TEXT NOT NULL,
  selected_topics_json TEXT NOT NULL,
  portfolio_json TEXT NOT NULL,
  action_summary_json TEXT NOT NULL,
  artifact_path TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hypothesis_portfolio_items (
  id TEXT PRIMARY KEY,
  cycle_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  hypothesis_id TEXT,
  research_idea_id TEXT,
  status TEXT NOT NULL,
  score REAL NOT NULL DEFAULT 0,
  thesis TEXT NOT NULL,
  evidence_ids_json TEXT NOT NULL,
  next_action_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(cycle_id, topic_id, thesis)
);

CREATE TABLE IF NOT EXISTS research_action_items (
  id TEXT PRIMARY KEY,
  cycle_id TEXT NOT NULL,
  topic_id TEXT NOT NULL,
  action_type TEXT NOT NULL,
  status TEXT NOT NULL,
  priority TEXT,
  target_ref_type TEXT,
  target_ref_id TEXT,
  action_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(cycle_id, topic_id, action_type, target_ref_type, target_ref_id)
);

CREATE TABLE IF NOT EXISTS codex_runs (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  step_id TEXT,
  status TEXT NOT NULL,
  prompt TEXT,
  trace_path TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE IF NOT EXISTS skill_candidates (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_evaluations (
  id TEXT PRIMARY KEY,
  skill_candidate_id TEXT NOT NULL,
  run_id TEXT,
  status TEXT NOT NULL,
  score REAL NOT NULL DEFAULT 0,
  eval_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS promotion_notes (
  id TEXT PRIMARY KEY,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  decision TEXT NOT NULL,
  note_md TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_entities_type_status ON entities(entity_type, status);
CREATE INDEX IF NOT EXISTS idx_entity_channels_entity ON entity_channels(entity_id, platform);
CREATE INDEX IF NOT EXISTS idx_entity_edges_from ON entity_edges(from_entity_id, edge_type);
CREATE INDEX IF NOT EXISTS idx_entity_edges_to ON entity_edges(to_entity_id, edge_type);
CREATE INDEX IF NOT EXISTS idx_raw_events_source ON raw_events(source_id, fetched_at);
CREATE INDEX IF NOT EXISTS idx_normalized_events_fingerprint ON normalized_events(fingerprint);
CREATE INDEX IF NOT EXISTS idx_source_documents_normalized ON source_documents(normalized_event_id);
CREATE INDEX IF NOT EXISTS idx_source_documents_url ON source_documents(source_url);
CREATE INDEX IF NOT EXISTS idx_document_blocks_doc ON document_blocks(document_id, block_index);
CREATE INDEX IF NOT EXISTS idx_document_chunks_doc ON document_chunks(document_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_evidence_spans_doc ON evidence_spans(document_id, claim_type);
CREATE INDEX IF NOT EXISTS idx_signal_events_branch ON signal_events(branch, score);
CREATE INDEX IF NOT EXISTS idx_candidate_items_status_priority ON candidate_items(status, priority);
CREATE INDEX IF NOT EXISTS idx_candidate_items_ref ON candidate_items(ref_type, ref_id);
CREATE INDEX IF NOT EXISTS idx_signal_scores_candidate ON signal_scores(candidate_id, created_at);
CREATE INDEX IF NOT EXISTS idx_signal_scores_status ON signal_scores(status, final_score);
CREATE INDEX IF NOT EXISTS idx_user_feedback_target ON user_feedback(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_user_feedback_type ON user_feedback(feedback_type, created_at);
CREATE INDEX IF NOT EXISTS idx_event_entities_entity ON event_entities(entity_id, role);
CREATE INDEX IF NOT EXISTS idx_artifacts_run ON artifacts(run_id, artifact_type);
CREATE INDEX IF NOT EXISTS idx_report_outputs_product ON report_outputs(product_id, status);
CREATE INDEX IF NOT EXISTS idx_publication_queue_status ON publication_queue(status, channel);
CREATE INDEX IF NOT EXISTS idx_learning_paths_status ON learning_paths(status, level);
CREATE INDEX IF NOT EXISTS idx_research_topics_status ON research_topics(status, priority);
CREATE INDEX IF NOT EXISTS idx_topic_evidence_topic ON topic_evidence(topic_id, strength);
CREATE INDEX IF NOT EXISTS idx_topic_evidence_ref ON topic_evidence(evidence_type, ref_id);
CREATE INDEX IF NOT EXISTS idx_topic_timeline_topic_date ON topic_timeline(topic_id, event_date);
CREATE INDEX IF NOT EXISTS idx_information_neurons_ref ON information_neurons(neuron_type, ref_id);
CREATE INDEX IF NOT EXISTS idx_information_neurons_activation ON information_neurons(state, activation_score);
CREATE INDEX IF NOT EXISTS idx_information_synapses_to ON information_synapses(to_neuron_id, synapse_type);
CREATE INDEX IF NOT EXISTS idx_information_synapses_from ON information_synapses(from_neuron_id, synapse_type);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_run ON analysis_runs(run_id, status);
CREATE INDEX IF NOT EXISTS idx_analysis_rounds_topic ON analysis_rounds(topic_id, lane_id);
CREATE INDEX IF NOT EXISTS idx_analysis_findings_topic ON analysis_findings(topic_id, finding_type);
CREATE INDEX IF NOT EXISTS idx_analysis_artifacts_run ON analysis_artifacts(run_id, status);
CREATE INDEX IF NOT EXISTS idx_analysis_artifacts_topic ON analysis_artifacts(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_research_hypotheses_topic ON research_hypotheses(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_expert_corpus_lens ON expert_corpus_documents(lens_id, trust_tier);
CREATE INDEX IF NOT EXISTS idx_expert_corpus_source ON expert_corpus_documents(source_id, document_type);
CREATE INDEX IF NOT EXISTS idx_expert_idea_signatures_lens ON expert_idea_signatures(lens_id);
CREATE INDEX IF NOT EXISTS idx_exploration_tasks_topic ON exploration_tasks(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_exploration_tasks_status ON exploration_tasks(status, priority);
CREATE INDEX IF NOT EXISTS idx_exploration_runs_task ON exploration_runs(task_id, status);
CREATE INDEX IF NOT EXISTS idx_experiment_runs_topic ON experiment_runs(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_experiment_artifacts_run ON experiment_artifacts(experiment_run_id);
CREATE INDEX IF NOT EXISTS idx_result_evaluations_run ON result_evaluations(experiment_run_id, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_observations_metric ON autoresearch_metric_observations(metric_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_autoresearch_baselines_metric ON autoresearch_baselines(metric_id, scope_type, scope_id);
CREATE INDEX IF NOT EXISTS idx_recommended_autoresearch_tasks_status ON recommended_autoresearch_tasks(status, domain, risk_level);
CREATE INDEX IF NOT EXISTS idx_autoresearch_mutation_proposals_task ON autoresearch_mutation_proposals(task_id, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_patch_plans_domain ON autoresearch_patch_plans(domain, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_patch_bundles_domain ON autoresearch_patch_bundles(domain, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_patch_executions_domain ON autoresearch_patch_executions(domain, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_candidate_patch_runs_domain ON autoresearch_candidate_patch_runs(domain, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_candidate_patch_evaluations_domain ON autoresearch_candidate_patch_evaluations(domain, status);
CREATE INDEX IF NOT EXISTS idx_autoresearch_candidate_patch_execution_results_domain ON autoresearch_candidate_patch_execution_results(domain, status);
CREATE INDEX IF NOT EXISTS idx_forecast_items_topic ON forecast_items(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_research_institute_cycles_run ON research_institute_cycles(run_id, status);
CREATE INDEX IF NOT EXISTS idx_hypothesis_portfolio_topic ON hypothesis_portfolio_items(topic_id, status, score);
CREATE INDEX IF NOT EXISTS idx_research_action_items_status ON research_action_items(status, priority);
CREATE INDEX IF NOT EXISTS idx_research_action_items_topic ON research_action_items(topic_id, status);
CREATE INDEX IF NOT EXISTS idx_skill_evaluations_candidate ON skill_evaluations(skill_candidate_id, status);
