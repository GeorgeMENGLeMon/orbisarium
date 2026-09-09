# Deployment Modes and Sizing

Date: 2026-05-26

## Summary

There are three realistic deployment modes for this system:

1. local-only
2. VPS-only
3. hybrid local + VPS

For a 24/7 intelligence system, the default recommendation is `hybrid`:

- VPS runs the deterministic collectors, candidate queue, scoring, storage, and daily reports.
- Local machine is used only for sources that require a personal logged-in browser session, such as
  private Zhihu surfaces.

This gives continuity without forcing every private source onto the VPS.

## What Actually Consumes Resources

### Lightweight components

- `systemd` timers and small Python processes
- SQLite reads/writes
- JSONL trace writing
- ranking/scoring without LLM calls
- report assembly from already-collected signals

These are cheap.

### Medium components

- local Postgres or Docker Postgres
- GitHub/arXiv/OpenAlex/API collectors
- normal HTML parsing, RSS parsing, dedupe, and candidate queue building

These are still manageable on a small machine.

### Heavy components

- headed browser automation
- Playwright persistent browser profiles
- screenshots and media assets
- Codex review/writer runs if many large prompts are prepared at once

This is where memory and disk start moving.

## Rough Memory Budget

These are practical planning ranges, not hard guarantees.

### Local / VPS baseline without browser

- Python scheduler + one active collector process: `80-200 MB`
- SQLite + JSONL heavy run but no Postgres: `120-300 MB`
- Local Postgres service: `120-350 MB` idle to light use
- Full small-node runtime with Postgres and scheduled jobs: `300-700 MB`

### With browser full-text collection

- One Playwright/Chromium instance, light page load: `250-600 MB`
- One persistent headed browser with several tabs/assets: `500 MB-1.2 GB`
- Browser + Python + Postgres together during active full-text scraping: `800 MB-1.8 GB`

### With Codex CLI execution

Codex inference is remote, so local memory is mostly:

- `codex exec` process + trace buffering: `50-150 MB`
- larger artifact preparation and JSON traces can temporarily add more, but this is still much
  cheaper than local model inference

## Disk / Storage Budget

Current repository snapshot on this machine:

- repo total: about `136 MB`
- `artifacts/`: about `53 MB`
- `.secrets/`: about `69 MB`

That is still small. The long-term storage story depends mainly on screenshots and raw page
artifacts.

### Expected growth

- text-only JSONL + SQLite + Markdown reports: roughly `10-100 MB/day`
- text plus selected screenshots/media: roughly `50-300 MB/day`
- heavy screenshot/archive mode: can easily become `1-5 GB/month` or more

### Practical retention rule

- Keep SQLite capsules and JSONL traces for all runs.
- Keep screenshots only for:
  - high-value items
  - failures
  - manual review items
- Move old run artifacts to object storage through `rclone`.

This keeps the always-on disk footprint modest.

## Can It Run On The Local Machine?

Yes, if your goal is:

- daytime use
- manual or semi-automatic collection
- private-source collection while your machine is on
- no strict 24/7 guarantee

No, if your requirement is:

- uninterrupted collection at night
- continued work while your laptop sleeps, shuts down, or loses network
- stable daily report generation regardless of your own device state

If the laptop is asleep, powered off, or offline, scheduled jobs stop. There is no reliable way
around that without another always-on machine.

## Can It Be 24/7 Only On The Local Machine?

Only if the local machine itself is effectively a server:

- always powered on
- never sleeps
- stable network
- enough free memory for browser and database tasks

That is workable on a desktop, Mac mini, home server, or NAS-like machine. It is usually not ideal
on a personal laptop.

## Recommended Deployment Modes

### Mode A: Local-only

Use when:

- you are still building the system
- you need personal logged-in sources first
- you do not need overnight continuity

Pros:

- simplest
- cheapest
- easiest to debug

Cons:

- stops when your machine sleeps or disconnects
- can interfere with your own browser workflows unless isolated profiles are used

### Mode B: VPS-only

Use when:

- you need continuous 24/7 collection
- most sources are public or API-accessible
- you can manually log in once for browser-based private sources through a virtual display if needed

Pros:

- continuous
- independent of your laptop
- clean systemd/service operations

Cons:

- private browser sources are harder
- some sites may re-verify after IP/device changes
- monthly cost is continuous

### Mode C: Hybrid

Use when:

- you want 24/7 public-source coverage
- you also want occasional or daily private-source collection

Design:

- VPS: X chain, official labs, papers, GitHub, forums, developer events, scoring, reports
- Local: Zhihu personal collection/follows/recommendations full text, rescue browser sessions

Pros:

- best balance
- cheaper than a large VPS with constant browser automation
- private sources stay under your own device/session

Cons:

- a small amount of orchestration complexity

## AI Provider Tooling In This Repo

Current model config:

- `codex_chatgpt_account`: active
- `openai_api`: disabled fallback
- `gemini`: disabled
- `siliconflow`: disabled
- `grok_xai`: disabled

Current runtime pattern:

- deterministic pipeline runs locally
- Codex is invoked only when needed through `codex exec --json`
- no local model inference is required

So the AI layer does not require a GPU server. The expensive part is uptime plus browser/database
work, not model hosting.

## Practical Recommendation

### Minimum viable always-on architecture

- `1-2 GB RAM` Linux VPS for deterministic pipeline only
- object storage or backup target for artifacts
- local machine for private-source logged-in browser collection

### Comfortable architecture

- `2-4 GB RAM` VPS
- Postgres + Python pipeline + occasional Codex review jobs
- browser automation only for selected sources, not all the time

### If you want everything always-on including browser work

- `4+ GB RAM` VPS or an always-on desktop/home server
- virtual display for browser login sources
- stricter storage retention policy

## Final Decision Rule

If the requirement is truly "24 hours, uninterrupted, even when my laptop sleeps or loses network",
then some always-on remote machine is required.

That machine can be:

- a paid VPS
- a free-tier cloud VM if you can obtain and keep one
- a home server / mini PC / always-on desktop

But it cannot reliably be only a personal laptop that is often offline at night.
