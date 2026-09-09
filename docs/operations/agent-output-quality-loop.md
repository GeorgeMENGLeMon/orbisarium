# Agent Output Quality Loop

Phase 8 added a generic evaluator-optimizer loop for research agents.
Phase 9 extends it into a shared-context semantic critic and orchestrator-worker loop.
The Phase 9.1 enhancement adopts the useful parts of Claude Code dynamic workflows: scripted orchestration, phase-level progress, worker capability declarations, tool restrictions, and inspectable run artifacts.
Phase 9.2 adds bounded child workflows so a worker can continue a deep-research slice without opening an independent context.

## Purpose

The system should not accept agent output just because a model returned valid JSON. A lane output can be syntactically valid and still be empty, generic, or unusable. The quality loop catches that before the output becomes an analysis artifact or report section.

## Runtime Flow

```text
evidence/context pack
-> deterministic quality evaluator
-> shared AgentSharedContext
-> CPA/ChatGPT semantic critic-orchestrator
-> shared-context worker dispatch when needed
-> critic-reviewed payload
-> final payload with _quality metadata
```

The loop writes:

```text
agent-quality-loop.jsonl
agent-shared-context/<context_id>.json
agent-workflow/<context_id>.json
agent-review/<context_id>.jsonl
agent-dispatch/<context_id>.jsonl
```

Each trace records:

- `agent_id`
- attempt number
- pass/fail status
- score
- blockers
- retry/completion events

The shared context artifact contains the topic, evidence ids, source documents, document chunks, prior analysis, rubric, non-goals, allowed scope, worker registry, and workflow policy. It is the only context workers may use.

## Claude Code Workflow Adaptation

Claude Code dynamic workflows move orchestration from turn-by-turn chat into a script that can coordinate many subagents, track phases, persist intermediate results, and support repeatable quality patterns. GetInformation adopts that idea as a Python-controlled workflow plan:

```text
semantic critic
-> workflow_plan
-> phases
-> task packets
-> shared-context workers
-> optional child workflow requests
-> child-workflow orchestrator approval/rewrite
-> dispatch trace
-> merged analysis artifact
```

The deliberate difference is context control. Claude Code subagents usually run in fresh conversations and return only final messages. For GetInformation, that would risk shallow or drifting research. Workers therefore receive:

- the same `context_id`
- the same evidence ids
- a compressed shared context
- a scoped `task_packet`
- explicit `scope_limits` and `non_goals`

Workers may specialize, but they do not own independent research state.
When a worker discovers that its assigned slice needs a smaller follow-up workflow, it can return `child_workflow_request` or `proposed_child_tasks`. Those are requests, not self-authorized subagent branches. A central `child_workflow_orchestrator` must approve, reject, or rewrite them when `require_child_workflow_orchestrator=true`; then the approved child tasks are validated and executed by the same Python orchestrator, with the same `context_id`, evidence ids, registry, limits, and trace.

## Deterministic Checks

The first evaluator is deterministic so it works without API keys:

- required fields must be present
- required lists cannot be empty
- output must exceed a minimum detail threshold
- source URL fields cannot be empty when required
- blockers are returned as machine-readable strings

Common blockers:

```text
missing_field:<field>
empty_list:<field>
empty_object:<field>
too_little_detail
missing_source_urls
```

## Semantic Critic

After deterministic checks pass, `agent_output_quality_critic` reviews the output semantically. It is routed through `config/research-agents.yaml` and defaults to CPA / ChatGPT high-reasoning models.

The critic scores:

- research depth
- hidden connection mining
- hypothesis quality
- experiment specificity
- method transfer
- evidence grounding
- personal research fit
- drift risk

The critic may return:

```text
pass
semantic_fail
needs_dispatch
blocked
```

If the output is shallow but repairable, the critic returns `dispatch_tasks`. These tasks do not create independent subagent sessions. They are executed inside the same Python contract with the same `context_id`.

The critic may also return a Claude Code style `workflow_plan`:

```json
{
  "workflow_id": "wf_deepen_signal",
  "description": "Cross-check source coverage, then design an experiment.",
  "phases": [
    {
      "phase_id": "coverage",
      "tasks": []
    },
    {
      "phase_id": "experiment",
      "tasks": []
    }
  ]
}
```

If both `workflow_plan` and flat `dispatch_tasks` are present, the workflow plan is treated as the canonical orchestration.

Each task packet must include:

```text
task_id
worker_agent_id
model_tier
objective
input_refs
required_output_fields
scope_limits
non_goals
success_criteria
```

Worker output must return:

```text
context_id
task_id
evidence_ids
claim_type
uncertainty
```

If a worker uses the wrong context, references unknown evidence, omits required output fields, creates direct `dispatch_tasks`, asks for more context without a bounded child workflow, or falls back because the model is unavailable, the worker result is rejected.

Workers may request continuation only through bounded child workflow fields:

```json
{
  "child_workflow_request": {
    "workflow_id": "wf_child_experiment",
    "description": "Design the ablation implied by the paper worker.",
    "phases": [
      {
        "phase_id": "experiment",
        "tasks": ["AgentTaskPacket objects"]
      }
    ]
  }
}
```

or:

```json
{
  "proposed_child_tasks": ["AgentTaskPacket objects"]
}
```

The `child_workflow_orchestrator` reviews these requests before execution. It may:

```text
approve
approved_rewritten
rejected
blocked
```

Approved or rewritten child workflows are then validated task-by-task. Child workflows are not independent subagents. They inherit the same shared context and are subject to:

```text
max_child_depth
max_child_tasks_per_worker
max_dispatch_tasks
max_phases
allow_worker_child_workflows
require_child_workflow_orchestrator
```

When a task is genuinely too complex for the provided context, the worker should not improvise a private research branch. It should return:

```json
{
  "needs_more_context": true,
  "context_request": {
    "missing": ["paper method section", "author affiliation evidence"],
    "reason": "The requested experiment design would otherwise be speculative."
  }
}
```

That output is a replan signal, not a successful worker result unless it also includes a bounded child workflow request that the child-workflow orchestrator approves or rewrites. The orchestrator can then add evidence collection or backfill tasks in a later workflow phase or a follow-up run, while the current artifact remains honest about the missing context.

Task packets are checked against the shared worker registry:

- unknown workers are blocked
- requested tools must be allowed for that worker
- `model_tier` must be one of `xhigh`, `high`, `mid`, or `gemini`
- `input_refs` must be known evidence ids

Workflow policy also caps phases and total dispatched tasks to prevent runaway loops.

## Retry Behavior

When deterministic or semantic output fails, the next attempt receives explicit feedback:

```text
Revision requirements from evaluator:
- Blockers: too_little_detail, empty_list:experiment_blueprints
- Increase concrete detail...
- Add at least one concrete experiment blueprint...
- Replace shallow/template content with specific mechanism, experiment, evidence, and next-step details.
```

The loop returns the first passing output. If all attempts fail, it returns the best available payload with:

```json
{
  "_quality": {
    "status": "fail",
    "attempt_count": 3,
    "blockers": ["too_little_detail"]
  }
}
```

Downstream gates can keep failed outputs out of formal reports or send them to backlog.

## Provider Routing

The loop is provider-agnostic. It can wrap:

- CPA / ChatGPT-compatible providers
- Codex CLI calls
- Vertex AI Gemini `generateContent`
- deterministic fallback agents

`config/research-agents.yaml` includes critic, worker, and Gemini reviewer lanes:

```text
critic_orchestrator_agent
agent_output_quality_critic
final_synthesis_critic
mid_extraction_worker
gemini_external_research_reviewer
gemini_cheap_scan_reviewer
```

The current implementation keeps deterministic evaluation as the hard floor and CPA / ChatGPT semantic critique as the second gate. Gemini can be routed as an external reviewer or cheap scan lane when Vertex authentication and billing are available, but it does not own final acceptance. No Google or CPA credentials are stored in the repo.

Semantic critique can be disabled for local smoke tests with:

```bash
GETINFO_ENABLE_SEMANTIC_CRITIC=0
```

When credentials are missing, the critic safely falls back to deterministic acceptance and records the skipped provider in AI trace metadata without storing secrets or full prompts.

## Integrated Lanes

Phase 8 routes these through the quality-checked wrapper:

- `daily_heavy` specialist lanes
- `research_expansion` lanes
- `research_invention` lanes

The `exploration_loop` keeps its existing critic/synthesizer loop, because it already has an explicit search-critique-synthesis cycle.

## Design Constraint

Workers are bounded subagents. They are scoped calls inside one contract run:

```text
same context_id
same evidence ids
same trace
same allowed scope
bounded child depth
```

This is deliberate. The system should use multiple model calls for depth, and it should let a useful worker continue a research slice. But it should not let worker agents drift away from the evidence pack, invent a parallel research universe, or silently exceed the run budget.

## References

- Claude Code dynamic workflows: https://code.claude.com/docs/en/workflows
- Claude Code subagents: https://code.claude.com/docs/en/agent-sdk/subagents
- Claude Code hooks: https://code.claude.com/docs/en/hooks
- Claude Code skills: https://code.claude.com/docs/en/skills
