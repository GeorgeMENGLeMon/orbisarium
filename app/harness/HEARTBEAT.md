# HEARTBEAT

Codex-only heartbeat is implemented by systemd timers.

- `getinfo-x.timer`: frequent X/person timeline collection.
- `getinfo-daily.timer`: daily report pipeline.
- `getinfo-weekly.timer`: source and skill evolution review.
- `getinfo-health.timer`: failed run triage and drift checks.

Codex Automations may mirror health summaries, but they are not the scheduler of record.
