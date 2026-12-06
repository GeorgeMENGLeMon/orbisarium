ALTER TABLE research_interrupts
  ADD COLUMN priority_score REAL NOT NULL DEFAULT -1;

CREATE INDEX IF NOT EXISTS idx_research_interrupts_pending
  ON research_interrupts(state, priority_score DESC, first_seen_at, id);
