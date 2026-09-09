# Codex-Only GetInformation Implementation Entry

Status: Active
Type: VPS Codex Execution Entry

This repository implements the Codex-only plan:

- No OpenClaw runtime dependency.
- Python + systemd own long-running execution.
- Postgres is the primary runtime store.
- SQLite, JSONL, and Markdown/HTML keep runs replayable and readable.
- Codex is invoked through `codex exec --json` or SDK only for judgment, writing, repair, and review.
- Codex Automations are optional audit helpers.

First implementation order:

1. `feat/00-runtime-harness`
2. `feat/01-storage`
3. `feat/02-source-manager`
4. `feat/03-x-chain`
5. `feat/04-people-graph`
6. `feat/05-collectors`
7. `feat/06-routing-quality`
8. `feat/07-reporting`
9. `feat/08-codex-supervisor`
10. `feat/09-skill-factory`

Minimum local verification:

```bash
python scripts/preflight.py --contract contracts/daily.yaml
python scripts/run_contract.py --contract contracts/daily.yaml --dry-run
pytest
```
