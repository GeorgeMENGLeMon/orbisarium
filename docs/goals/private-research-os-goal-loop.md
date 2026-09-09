# Private Research OS Goal Loop

This file is the repo-local operating contract for moving GetInformation from
partial scaffolds toward a working private research operating system.

The full autonomous rebuild objective is stored in
`docs/goals/ultra-dossier-first-rebuild-goal.md`. The approved architecture and executable plans
are the source of truth; this status loop is an observation aid and must not replace behavioral
acceptance with path-existence scoring.

The goal loop exists because this project must not treat plans, schemas, or
placeholder modules as completion. Each major dimension is tracked through
explicit stages:

```text
planned -> scaffolded -> implemented -> tested -> exercised_end_to_end -> production_ready
```

## Runtime Entry

Run:

```bash
python3 scripts/goal_loop_status.py
```

The command reads `config/goal-loop.yaml`, checks current evidence, and writes:

```text
artifacts/goals/<date>/progress-<timestamp>.json
artifacts/goals/<date>/scoreboard-<timestamp>.md
artifacts/goals/latest/progress.json
artifacts/goals/latest/scoreboard.md
```

`latest` is refreshed on every invocation. Timestamped history is written only
when the evaluated goal state changes or the configured
`snapshot_interval_seconds` checkpoint elapses. This preserves an inspectable
timeline without allowing an unchanged high-frequency loop to create thousands
of redundant progress files.

## Safe Autopilot Entry

Run:

```bash
python3 scripts/goal_loop_autopilot.py --repo-root .
```

The autopilot reads the same goal-loop state, selects the first unfinished
high-impact gate, classifies its remediation command, and writes:

```text
artifacts/goals/<date>/goal-autopilot-<timestamp>.json
artifacts/goals/<date>/goal-autopilot-<timestamp>.md
artifacts/goals/latest/goal-autopilot.json
artifacts/goals/latest/goal-autopilot.md
```

Use `--execute` only for safe local validation. The first version executes only
allowlisted repo-local Python validation scripts. It refuses to run SSH, sudo,
systemd, gcloud auth, Azure CLI, Docker, secret writes, or provider activation
steps. Those steps become explicit operator handoff artifacts instead of hidden
side effects.

## Continuation Rule

Every continuation should:

1. Read the latest goal-loop progress artifact.
2. Identify the weakest high-impact dimension.
3. Move that dimension one stage forward with real implementation.
4. Add or update deterministic tests.
5. Produce an inspectable artifact, WebUI surface, dry-run, or end-to-end trace
   when moving from `tested` to `exercised_end_to_end`.
6. Re-run `scripts/goal_loop_status.py`.

## Completion Rule

A dimension is not complete because code exists. It is complete only when the
configured evidence proves the requested stage. If a broad requirement is
represented by a narrow check, strengthen the check instead of claiming the
dimension is done.

The full goal is complete only when every configured dimension reaches
`production_ready` and the end-to-end system can collect, preserve original
evidence, build graphs, run deep research, generate invention hypotheses,
compile experiments, render reports, expose dashboard status, push results,
backup/restore, and update its self-evolution backlog.
