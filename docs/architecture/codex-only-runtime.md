# Codex-Only Runtime Architecture

The system does not depend on OpenClaw. OpenClaw planning ideas are kept only as architectural
inspiration: contracts, trace, heartbeat, skills, and controlled promotion.

## Runtime

```text
systemd -> Python contract runner -> storage/trace/quality -> Codex exec when needed
```

Codex Automations are optional review jobs, not the scheduler of record.

## Storage

- Postgres: long-term runtime truth.
- SQLite: run capsules and local FTS/cache.
- JSONL: audit and replay truth.
- Markdown/HTML: human and agent readable exports.
- S3-compatible archive via rclone: migration layer.

Detailed DBMS and redundancy policy: `docs/architecture/data-storage-dbms.md`.
