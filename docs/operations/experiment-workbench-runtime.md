# Experiment Workbench Runtime

Phase 6 turns `experiment_blueprints` into a small research workbench instead of leaving them as passive report text.

## Runtime Flow

```text
research_invention / daily_heavy
-> experiment_blueprints
-> experiment.compile
-> experiment_runs
-> experiment_artifacts
-> result_evaluations
-> experiment.execute
-> guarded execution artifacts
-> experiment.decide
-> experiment_decisions
-> human-reviewable keep/revert/proposal artifacts
-> WebUI experimentBacklog
```

## Scheduling Rules

- `smoke_test` costs `1` budget point.
- `reproduction` costs `2` budget points.
- `ablation` costs `2` budget points.
- `extension` and `new_benchmark` cost `3` budget points.
- `system_build` and `one_to_two_month_project` cost `4` budget points.
- A blueprint is compiled into an `experiment_run` only when it fits the contract budget.
- Missing dataset, code plan, compute estimate, metric, or minimal experiment fields create a `blocked` evaluation instead of a vague plan.

Blueprint statuses:

```text
candidate -> compiled_ready
candidate -> compiled_blocked
compiled_ready -> validated_proposal
compiled_ready -> failed_revert_recommended
compiled_ready -> blocked_rejected
compiled_ready -> needs_metric_review
```

Deferred blueprints remain `candidate` so the next budget window can pick them up.

## Standalone Contract

Run manually:

```bash
PYTHONPATH=src python3 scripts/run_contract.py --contract contracts/experiment-workbench.yaml
```

The standalone contract writes:

- `experiment-loop.jsonl`
- `experiment-executor.jsonl`
- `experiment-decision-loop.jsonl`
- `experiments/*.md`
- `experiment-executions/*.json`
- `artifacts/evolution/experiment-decisions/*.json`
- `run.sqlite`

## VPS Timer

Install these units on the VPS:

```text
systemd/getinfo-experiments.service
systemd/getinfo-experiments.timer
```

Default cadence:

```text
OnBootSec=40m
OnUnitActiveSec=4h
Persistent=true
```

This cadence is intentionally slower than exploration. The system should first discover and analyze; experiment compilation then turns only high-value ideas into concrete plans.

## WebUI Visibility

The Python WebUI exposes experiment state in:

```text
window.GETINFO_SERVER_DATA.experimentBacklog
```

The payload includes:

- `counts`: blueprint counts by status.
- `decisionCounts`: experiment decision counts by `keep_proposal`, `revert_recommended`, `blocked_rejected`, and `needs_review`.
- `items`: top candidate/compiled experiment blueprints.
- `recentRuns`: recently compiled experiment runs with readiness evaluation status.

The dashboard Action Queue now includes experiment blueprints after active exploration tasks and before ordinary candidate items.

## Boundary

Phase 7 adds a guarded execution step, but it is intentionally narrow.

Allowed automatic modes:

```json
{
  "execution": {
    "mode": "deterministic_metric",
    "metric_name": "pass_rate",
    "baseline_score": 0.42,
    "candidate_score": 0.55,
    "minimum_delta": 0.05
  }
}
```

This mode compares already-collected scores, writes an `experiment_execution_result_json` artifact, updates `experiment_runs.status`, and updates `result_evaluations`.

Sandboxed Python smoke test:

```json
{
  "execution": {
    "mode": "python_script_smoke_test",
    "timeout_seconds": 10,
    "entrypoint": "run_experiment.py",
    "files": [
      {
        "path": "run_experiment.py",
        "content": "..."
      }
    ],
    "expected_metrics_file": "metrics.json",
    "pass_condition": {"metric": "delta", "op": ">=", "value": 0.05}
  }
}
```

Sandboxed pytest smoke test:

```json
{
  "execution": {
    "mode": "pytest_smoke_test",
    "timeout_seconds": 15,
    "files": [
      {"path": "module.py", "content": "..."},
      {"path": "test_module.py", "content": "..."}
    ],
    "pytest_args": ["test_module.py"]
  }
}
```

The sandbox is intentionally small:

- files are written only under `artifact_dir/experiment-sandboxes/<experiment_run_id>/`
- absolute paths and `..` paths are rejected
- inherited environment is stripped down and does not include model/API secrets
- execution has a timeout
- network/secret/destructive patterns are blocked before execution
- stdout, stderr, metrics, and execution result JSON are archived

Blocked modes:

- arbitrary shell commands
- arbitrary Python snippets
- notebook execution
- model training
- cloud compute spending
- browser/login/private automation

Blocked experiments are marked `blocked_guardrail` with an inspectable guardrail artifact. A later phase can add real notebook or repo execution, but only with explicit sandbox, cost, timeout, network, and artifact controls.

## AutoResearch Decision Loop

Phase 8 closes the Karpathy-style loop:

```text
experiment_blueprints
-> experiment_runs
-> result_evaluations / execution metrics
-> experiment_decisions
-> keep_proposal | revert_recommended | blocked_rejected | needs_review
```

Decision rules are deliberately conservative:

- `passed` evaluation with `passed_threshold=true` becomes `keep_proposal`.
- `failed` evaluation becomes `revert_recommended`.
- guardrail-blocked execution becomes `blocked_rejected`.
- incomplete metric evidence becomes `needs_review`.

Every decision writes a proposal artifact under:

```text
artifacts/evolution/experiment-decisions/
```

Proposal artifacts always require human approval and never allow direct production mutation. This means the system can autonomously test and judge candidate improvements, but it cannot activate providers, edit secrets, delete sources, or deploy risky code without a separate approval path.
