ALTER TABLE research_processes
  ADD COLUMN updated_at_epoch DOUBLE PRECISION NOT NULL DEFAULT -1;

CREATE INDEX IF NOT EXISTS idx_research_processes_state_updated_epoch
  ON research_processes(state, updated_at_epoch ASC, id ASC);
