CREATE INDEX IF NOT EXISTS idx_research_processes_state_priority_epoch
  ON research_processes(state, priority_score DESC, updated_at_epoch ASC, id ASC);
