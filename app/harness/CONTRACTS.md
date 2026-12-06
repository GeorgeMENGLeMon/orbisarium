# CONTRACTS

Contracts define repeatable runs.

Required fields:

- `id`
- `description`
- `preflight`
- `steps`
- `artifacts`

Every contract creates a run id, trace JSONL, optional SQLite capsule, and final status.
