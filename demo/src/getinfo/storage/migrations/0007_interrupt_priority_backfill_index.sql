CREATE INDEX IF NOT EXISTS idx_research_interrupts_priority_backfill
  ON research_interrupts(priority_score, id);
