CREATE INDEX IF NOT EXISTS idx_research_processes_state_oldest
  ON research_processes(state, updated_at ASC, id ASC);
