# Dynamic Research Agents

GetInformation can route deep research lanes through a CPA / ChatGPT-compatible API endpoint. This is used for `ai_mode: dynamic` contracts.

The production pattern is:

```text
configure provider auth
-> run AI provider readiness
-> run post-auth activation
-> daily-heavy dynamic contract
-> Expert Lens acceptance
-> goal-loop scoreboard refresh
```

Use the post-auth activation runner when you want the VPS to move from "credentials are present" to "the real deep research chain has been exercised."

If you need to hand the auth step to Atlas, another Codex chat, or yourself in
a terminal, generate a safe handoff first:

```bash
cd /opt/getinformation/repo
sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_handoff.py --profile vps_public
```

This writes both JSON and Markdown under:

```text
/opt/getinformation/artifacts/deployment/ai-provider-handoff-*.json
/opt/getinformation/artifacts/deployment/ai-provider-handoff-*.md
```

The handoff records provider readiness, the recommended provider path, exact
setup/verification/activation commands, and current blockers. It does not
include API keys, OAuth tokens, Authorization headers, or private prompts.

## Environment

Set secrets in the shell, launchd, systemd environment file, or a local `.env` loader that is not committed.

```bash
export CPA_API_KEY="..."
export CPA_BASE_URL="https://your-cpa-endpoint.example/v1"
export GETINFO_CPA_MODEL="gpt-5.6-sol"
export GETINFO_CPA_API_STYLE="auto"
export GETINFO_PREFLIGHT_HALF_OPEN_PROBE="1"
export GETINFO_PROVIDER_HALF_OPEN_COOLDOWN_SECONDS="60"
export GETINFO_PREFLIGHT_HALF_OPEN_TIMEOUT_SECONDS="120"
export GETINFO_RESEARCH_AGENTS_CONFIG="config/research-agents.yaml"
```

`GETINFO_CPA_MODEL` is an optional global operator override. Production config
accepts only model IDs declared under `operator_model_overrides`; an unknown ID
fails closed instead of inheriting another model's capability claims. Leave it
unset to preserve the per-agent Sol/Terra assignments in
`config/research-agents.yaml`.

`GETINFO_CPA_API_STYLE=auto` tries the Responses API first and falls back to Chat Completions if the endpoint returns an unsupported-style HTTP 400 or 404.

Long-running contracts also use persistent run leases and step receipts. A
supervised restart reuses the same `run_id`, verifies the code/config input hash,
and resumes at the first incomplete step. Three consecutive transient provider
failures open the provider circuit; after the configured cooldown, preflight
runs one content-free JSON conformance probe. Only a successful probe closes the
circuit. Authentication, authorization, and capability failures remain blocked
and are never bypassed by this recovery path.

Dynamic dispatch has a second, finer recovery boundary. Every successful worker
result is stored under `agent-worker-results/<context_id>/` with hashes of the
shared context, task packet, and output. An identical task can reuse that result
after a process restart; changed evidence, scope, required fields, or context
invalidates it. A malformed worker response is retried in isolation with its
exact validation blockers, up to `workflow_policy.max_worker_attempts`, while
already successful workers are preserved. `resume_worker_outputs` can disable
this behavior for diagnostics, but remains enabled for production research.

Supported API styles:

- `auto`
- `responses`
- `chat_completions`

## Routing

Agent routing lives in `config/research-agents.yaml`.

Each route can set:

- `provider`: currently `cpa_chatgpt` for the CPA/OpenAI-compatible adapter.
- `model`: model label sent to the CPA endpoint.
- `api_style`: `auto`, `responses`, or `chat_completions`.
- `reasoning_effort`: execution effort sent to the provider: `high`, `xhigh`, or
  `max` for research work. This is separate from the capability rank used by
  the router.
- `timeout`: per-agent timeout in seconds.

Contracts use:

```json
{"type": "research_invention.mine", "ai_mode": "dynamic"}
```

The runtime resolves the concrete provider/model from `config/research-agents.yaml`.

The Sub2API `/models` response is discovery data, not a health proof. GetInformation
only treats a model as usable after a real synthetic generation probe succeeds.
The verified 2026-07-11 catalog is recorded in `config/models.yaml` under
`sub2api_openai_oauth_catalog`:

- `gpt-5.6-sol` is the default for high-reasoning critique, orchestration,
  research invention, and final synthesis.
- `gpt-5.6-sol` uses `high` for bounded analysis and teaching, `xhigh` for
  research/graph/lineage work, and `max` for orchestration, invention,
  cross-lens debate, critique, and final synthesis.
- `gpt-5.6-terra` is used only for bounded mechanical extraction and
  normalization workers.
- `gpt-5.6-luna` and `gpt-5.4-mini` are available for later fast-scan routes.
- `gpt-5.3-codex-spark` is debug-only: runtime, collector failure, test failure,
  and trace diagnosis. The registry rejects it for research synthesis,
  invention, debate, or semantic-critic agents, even if a global model override
  points to Spark.
- `codex-auto-review` is a review-only candidate.

`gpt-image-2` is a separate media capability. Seeing it in `/models` does not
authorize image generation. A live probe currently returns
`blocked_group_capability` until image generation is enabled for the Sub2API
group and a payload-level image smoke test passes.

Normal dynamic research does not use a private evidence request as an implicit
provider test. A configured provider remains unroutable until
`scripts/model_provider_smoke.py` has written a matching live receipt for its
provider, model, endpoint, runtime profile, and tested capabilities. Only the
synthetic smoke command is allowed to select `configured` health.

Provider fallback is also privacy-scoped. Public evidence may use the declared
provider chain. `private_personalized` evidence may use its first approved
provider only; failure does not export the same evidence pack to a second
provider. `restricted` evidence cannot leave the process. Traces record only
the privacy scope and allowed provider IDs, never the evidence content.

## Smoke Test

Use a dry run first:

```bash
pytest tests/test_ai_agent_lanes.py -q
```

Then run a small contract dry run:

```bash
python -m getinfo.pipeline.contract_runner contracts/daily-heavy-intelligence.yaml --dry-run
```

If `CPA_API_KEY` is missing, dynamic agents skip safely and return deterministic fallbacks. This is expected for local tests without credentials.

Tests are network-isolated by default. CPA and Gemini transports reject network
access when `GETINFO_ENV=test`; a test using a local fake transport must opt in
with `GETINFO_ALLOW_TEST_PROVIDER_NETWORK=1`. Production must not set this flag.

## VPS Post-Auth Activation

After you finish one of the provider auth paths on the VPS, run:

```bash
cd /opt/getinformation/repo
sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute
```

Without `--execute`, the same command writes a plan artifact only:

```bash
sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public
```

The activation runner performs these steps in order:

1. `ai_provider_readiness`: verifies that at least one configured high-reasoning provider can be selected.
2. `daily_heavy_dynamic_contract`: runs `contracts/daily-heavy-intelligence.yaml`.
3. `expert_lens_acceptance`: checks that the Expert Lens RAG + Debate artifact meets the quality gate.
4. `goal_loop_status`: refreshes the private research OS scoreboard even when readiness fails.

If readiness fails, the runner does not run daily-heavy or Expert Lens. It writes a deployment artifact explaining the missing provider state:

```text
/opt/getinformation/artifacts/deployment/ai-provider-activation-*.json
```

### Always-On Provider Watcher

The VPS also has a scoped systemd watcher for this exact handoff point:

```text
getinfo-ai-provider-watcher.timer
getinfo-ai-provider-watcher.service
```

Its job is narrow: after manual provider auth changes, it periodically re-runs
provider readiness and post-auth activation without depending on an interactive
SSH session. Verify only this watcher, without checking unrelated or currently
manual schedules:

```bash
cd /opt/getinformation/repo
GETINFO_HOME=/opt/getinformation GETINFO_RUNTIME_PROFILE=vps_public \
  .venv/bin/python scripts/autopilot_readiness.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --check-systemd-runtime \
  --schedule-id ai_provider_activation_watcher
```

The readiness artifact is written under:

```text
/opt/getinformation/artifacts/health/autopilot-readiness-*.json
```

A passing watcher artifact proves the schedule file, target script, rendered
systemd units, installed timer, and live timer state are all aligned. It does
not mean a high-reasoning provider is already usable; that remains a separate
`ai-provider-readiness-*.json` gate.

When readiness is blocked, the watcher also persists a durable manual repair
task into the runtime state DB:

```text
exploration_tasks.task_type = ai_provider_readiness_repair
exploration_tasks.status = blocked
```

This keeps the blocker visible to WebUI, backup/restore, goal-loop status, and
self-evolution views. It is intentionally a manual task: the system may remind,
handoff, and verify, but it must not invent credentials or mark dynamic research
ready until a real provider passes readiness.

To refresh only this blocked task without running activation:

```bash
cd /opt/getinformation/repo
sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_blocker_task.py --profile vps_public
```

### Vertex Gemini on VPS

The VPS already supports the non-secret config path:

```bash
GCP_PROJECT_ID=...
GCP_LOCATION=...
```

Vertex still requires application-default credentials on the VPS account:

```bash
ssh info
gcloud auth application-default login --no-launch-browser
cd /opt/getinformation/repo
sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile vps_public --execute
```

This login step intentionally stays manual because it issues a browser/device auth code and should not be hidden inside an unattended script.

### CPA / Gemini API-Key Path

If you prefer API keys instead of Vertex ADC, first install them into the protected VPS env file from a trusted local shell:

```bash
python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider cpa --include-secrets
python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider gemini --include-secrets
```

Then run the same activation command on the VPS.

If your local shell does not export the key, point the bootstrapper at a
dotenv-style file or a CPA/OpenAI-compatible JSON file instead. Precedence is:
JSON file < dotenv file < current shell environment. Artifacts redact secret
values:

```bash
python3 scripts/ai_provider_bootstrap.py \
  --profile vps_public \
  --host info \
  --provider gemini \
  --include-secrets \
  --env-file /path/to/provider.env
```

For a CPA JSON file:

```bash
python3 scripts/ai_provider_bootstrap.py \
  --profile vps_public \
  --host info \
  --provider cpa \
  --include-secrets \
  --json-file /path/to/cpa-provider.json
```

Supported dotenv forms include:

```text
GEMINI_API_KEY=...
export GEMINI_API_KEY='...'
GETINFO_GEMINI_API_MODEL=gemini-2.5-pro
```

Supported CPA JSON shapes include:

```json
{
  "api_key": "...",
  "base_url": "https://your-cpa-endpoint.example/v1",
  "model": "gpt-5.6-sol",
  "api_style": "auto"
}
```

or:

```json
{
  "providers": {
    "cpa": {
      "api_key": "...",
      "base_url": "https://your-cpa-endpoint.example/v1",
      "model": "gpt-5.6-sol"
    }
  }
}
```

### Codex CLI Fallback Path

Codex CLI is treated as a fallback provider only when it can run
non-interactively. A binary on `$PATH` is not enough, because an installed but
unauthenticated CLI would make dynamic research look ready and then fail inside
Expert Lens.

Readiness runs a tiny `codex exec` smoke probe by default:

```bash
GETINFO_CODEX_READINESS_SMOKE=1 python3 scripts/ai_provider_readiness.py --profile vps_public
```

For isolated local tests only, you can disable the smoke check:

```bash
GETINFO_CODEX_READINESS_SMOKE=0 python3 scripts/ai_provider_readiness.py --profile vps_public
```

Production should keep the smoke probe enabled.

## Secret Safety

The CPA API key is only read from environment variables:

- `CPA_API_KEY`
- `GETINFO_CPA_API_KEY`

The runtime does not write these values to repo files, reports, SQLite capsules, JSONL traces, or WebUI output. AI traces record only:

- `agent_id`
- `provider`
- `model`
- `api_style`
- `status`
- `error_type`

The trace intentionally does not store Authorization headers, full prompts, or private source text.

The post-auth activation runner also redacts known secret values from captured stdout/stderr before writing deployment artifacts.
