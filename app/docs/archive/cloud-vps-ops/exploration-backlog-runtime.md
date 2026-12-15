# Exploration Backlog Runtime

Phase 5 turns `exploration_tasks` into a scheduled backlog instead of a passive table.

## Runtime Flow

```text
research_expansion / exploration_synthesis
-> exploration_tasks
-> exploration.schedule
-> exploration.execute(require_queued=true)
-> exploration_source_markdown
-> document_grounding.ensure
-> topic.assign_backfill
-> information_neurons.build
```

## Scheduling Rules

- Public tasks can move from `candidate` to `queued`.
- Private/browser/login tasks stay `candidate` unless a local run explicitly sets `execute_private=true`.
- Each task consumes budget points:
  - paper / lineage / lab / contextual / author tasks: `2`
  - private / browser / logged-in tasks: `3`
  - other public tasks: `1`
- The default standalone contract budget is `12` points per run.

## VPS Timer

Install these units on the VPS:

```text
systemd/getinfo-exploration.service
systemd/getinfo-exploration.timer
```

The timer runs the standalone contract:

```text
contracts/exploration-backlog.yaml
```

Default cadence:

```text
OnBootSec=25m
OnUnitActiveSec=1h
Persistent=true
```

## WebUI Visibility

The Python WebUI exposes backlog state in `window.GETINFO_SERVER_DATA.explorationBacklog`.

The payload includes:

- `counts`: task counts by status.
- `privacyCounts`: task counts by privacy scope.
- `items`: top queued/candidate/blocked tasks.

The dashboard Action Queue prioritizes queued exploration tasks before ordinary candidate items.

## Important Safety Boundary

VPS public runs must not execute private logged-in work. Zhihu/browser/profile tasks remain local/hybrid unless explicitly enabled in a separate local contract.
