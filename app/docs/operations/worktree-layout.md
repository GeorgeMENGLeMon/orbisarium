# Worktree Layout

Suggested VPS layout:

```text
/opt/getinformation/
  repo/
  worktrees/
    main/
    integration-codex-runtime/
    feat-00-runtime-harness/
    feat-01-storage/
    feat-02-source-manager/
    feat-03-x-chain/
    feat-04-people-graph/
    feat-05-collectors/
    feat-06-routing-quality/
    feat-07-reporting/
    feat-08-codex-supervisor/
    feat-09-skill-factory/
  data/
  secrets/
  backups/
```

Create worktrees from the repo root:

```bash
git checkout -b integration/codex-runtime
git worktree add ../worktrees/feat-00-runtime-harness -b feat/00-runtime-harness integration/codex-runtime
```

Codex repair jobs should work inside feature worktrees, not the production checkout.
