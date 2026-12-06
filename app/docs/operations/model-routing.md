# Model Routing

GetInformation uses models as specialist lanes, not as the database or scheduler.
Python owns runtime, provenance, retries, traces, and quality gates. AI models own
analysis, critique, synthesis, and writing only after the evidence pack exists.

## Current Runtime Modes

Set `GETINFO_AI_MODE` before running an intelligence contract.

```bash
export GETINFO_AI_MODE=codex_high
export GETINFO_CODEX_MODEL="gpt-5.5-high"
```

`codex_high` calls:

```text
codex exec --model "$GETINFO_CODEX_MODEL"
```

If `GETINFO_CODEX_MODEL` is not set, Codex uses its own default model. This is
intentional because GPT-5.5 / GPT-5.5 Pro availability is account and rollout
dependent inside ChatGPT/Codex.

```bash
export GETINFO_AI_MODE=vertex_gemini
export GETINFO_VERTEX_GEMINI_MODEL="gemini-3.5-flash"
```

`vertex_gemini` calls Vertex AI `generateContent` with Google application default
credentials:

```bash
gcloud auth application-default login
```

The active endpoint is:

```text
projects/$GCP_PROJECT_ID/locations/$GCP_LOCATION/publishers/google/models/$GETINFO_VERTEX_GEMINI_MODEL:generateContent
```

## Recommended Roles

| Role | Provider | Mode | Default / Suggested Model |
| --- | --- | --- | --- |
| Deep daily analysis | Codex / ChatGPT account | `codex_high` | `GETINFO_CODEX_MODEL`, e.g. GPT-5.5 High when available |
| Research expansion synthesis | Codex / ChatGPT account | `codex_high` | same as above |
| Agent output quality critic | Vertex Gemini / CPA | `dynamic` or `vertex_gemini` | `agent_output_quality_critic` route, default Gemini external reviewer when configured |
| External second opinion | Vertex Gemini | `vertex_gemini` | `gemini-3.5-flash` |
| Cheap high-volume review | Vertex Gemini | `vertex_gemini` | `gemini-3.1-flash-lite` |
| Long-context Gemini review | Vertex Gemini | `vertex_gemini` | `gemini-3.1-pro-preview` when available |
| Visual summary | Gemini media / Codex imagegen | pending media adapter | `gemini-3.1-flash-image`, `gemini-3-pro-image`, or Codex imagegen |
| Audio summary | Gemini audio | pending audio adapter | `gemini-3.1-flash-tts-preview` |

## Gemini Catalog Notes

The text adapter supports `generateContent`-compatible Gemini models. The model
catalog in `config/models.yaml` also records image, audio, video, music, and
managed research models, but those require dedicated adapters before they can be
used in the pipeline.

Do not route image/TTS/Live/Veo/Lyria models through `run_ai_json_agent` until a
matching adapter exists.

## Verification

Use the external orchestration smoke test first:

```bash
/Users/mengqingliu/Project/AI_Model_Orchestration/Bin/aim smoke
```

Then test the GetInformation provider:

```bash
cd /Users/mengqingliu/Project/GetInformation/getinformation-codex
GETINFO_AI_MODE=vertex_gemini \
GETINFO_VERTEX_GEMINI_MODEL=gemini-3.5-flash \
python3 - <<'PY'
from pathlib import Path
from getinfo.intelligence.ai_agents import run_ai_json_agent

print(run_ai_json_agent(
    agent_id="vertex_smoke",
    task="Return JSON with summary='ok'.",
    evidence_pack={"smoke": True},
    output_contract={"summary": "string"},
    artifact_dir=Path("artifacts/model-smoke"),
    run_id="vertex_smoke",
    mode="vertex_gemini",
    fallback={"summary": "fallback"},
))
PY
```

If the response falls back with `PERMISSION_DENIED`, fix the Google Cloud project
billing, Vertex AI API, IAM permissions, or application default credentials.

## Quality Loop

Phase 8 wraps daily-heavy, research-expansion, and research-invention lanes with
an evaluator-optimizer loop. The hard gate is deterministic and works without
credentials; Vertex Gemini can be used as an external reviewer lane through
`config/research-agents.yaml` once credentials are valid.

Relevant routes:

```text
agent_output_quality_critic
gemini_external_research_reviewer
gemini_cheap_scan_reviewer
```
