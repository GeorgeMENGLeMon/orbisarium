# RUNBOOK

## Failed Preflight

1. Inspect `artifacts/runs/<date>/<run_id>/trace.jsonl`.
2. Check storage, disk, secrets, disabled providers, and network policy.
3. Do not start collectors until preflight passes.

## Failed Collector

1. Mark only that source failed.
2. Update `source_health`.
3. Continue unrelated sources when the contract permits.

## Failed Codex Run

1. Preserve raw Codex JSONL trace.
2. Record failure in `codex_runs`.
3. Create a repair proposal; do not mutate production config directly.
