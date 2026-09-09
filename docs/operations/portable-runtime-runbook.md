# Portable Runtime Migration Runbook

Date: 2026-06-11

This runbook explains how to move GetInformation between a Mac, DigitalOcean VPS, Azure Student VM, Google Cloud VM, or any normal Linux PC without depending on macOS-only state.

## Core Rule

Portable state is:

```text
repo config/contracts/harness/docs/systemd
runtime artifacts/runs
runtime artifacts/reports
public source-document objects referenced by runtime.sqlite
optional runtime data/cache
optional Postgres dump
manifest.json
```

Non-portable secrets are intentionally excluded:

```text
.env secrets
provider API keys
~/.codex/auth.json
rclone config
browser profiles / cookies
Zhihu or other logged-in sessions
private/private_personalized source-document objects
```

Those must be re-provisioned per machine.

The portable exporter follows the runtime database rather than copying the
entire object store. It includes content-addressed source objects referenced by
public document versions and representations, verifies their SHA-256 values
before export, and records object counts and bytes in
`manifest.json.public_source_objects`. Private and unclassified objects are
excluded. Move private captures with an explicitly approved private capsule,
not with the public VPS bundle.

## Runtime Profiles

Use one of:

```text
local_dev    = current repo/local Mac development
vps_public   = Linux VPS public-source runtime, no private browser login
vps_full     = Linux VPS with explicitly configured private browser profile
portable_pc  = generic PC/server runtime
```

Recommended for Azure Student:

```text
GETINFO_RUNTIME_PROFILE=vps_public
GETINFO_HOME=/opt/getinformation
GETINFO_REPO=/opt/getinformation/repo
GETINFO_RUNTIME_STATE_DB=/opt/getinformation/data/runtime.sqlite
```

The system still writes a per-run `run.sqlite` capsule under artifacts for
inspection and replay. Long-running deployments should also keep a runtime state
DB. The contract runner imports state before steps start, then upserts the
finished capsule back to the state DB.

Contracts support two explicit import modes:

- `full` (the backward-compatible default) copies the complete SQLite continuity
  state. Use it for recovery, migration, and small local runtimes.
- `projected` builds a dependency-aware capsule around declared topic, source,
  and expert-lens IDs. It keeps the reachable documents, chunks, dossier state,
  graph context, experiments, and pending research work while excluding unrelated
  historical bulk. Production dossier contracts should prefer this mode.

Projection never deletes or compacts the long-lived runtime DB. Export remains
an idempotent upsert, so newly collected evidence and research results return to
the full continuity store without removing unrelated topics.

Example:

```json
{
  "runtime_state": {
    "import_projection": {
      "mode": "projected",
      "topic_ids": ["topic_kernel_design_autoresearch"],
      "source_ids": ["src_kda_github"],
      "lens_ids": ["minimal_builder_systems_lens"]
    }
  }
}
```

This preserves the loop across systemd/cron runs:

```text
run N analysis/debate -> exploration_tasks
-> runtime.sqlite
-> run N+1 schedule/execute
-> refreshed runtime.sqlite
```

If `GETINFO_RUNTIME_STATE_DB` is not set, `vps_public` defaults to:

```text
{GETINFO_HOME}/data/runtime.sqlite
```

Set `GETINFO_DISABLE_RUNTIME_STATE=1` only for isolated one-off tests.

## Contract Runtime Capability Gates

Contracts should declare machine-specific requirements on the step itself.
This keeps the same repo portable across Mac, Azure, DigitalOcean, and a generic
Linux VPS without relying on memory or comments.

Use `requires_capabilities` for private or local-only work:

```json
{
  "id": "import_private_personal_feeds",
  "type": "collector.personal_feeds",
  "requires_capabilities": ["private_browser_sources"],
  "db_path": "artifacts/personal-feeds/personal-feeds.sqlite"
}
```

Useful capability names currently come from `config/runtime-profiles.yaml`:

```text
private_browser_sources
macos_automation
systemd_timers
headless_browser
```

You can also use profile gates:

```json
{
  "id": "mac_only_snapshot",
  "type": "collector.personal_feeds",
  "allowed_profiles": ["local_dev"]
}
```

or:

```json
{
  "id": "do_not_run_on_vps",
  "type": "collector.personal_feeds",
  "forbidden_profiles": ["vps_public"]
}
```

When a step is not allowed for the active runtime, the contract runner does not
fail the run. It writes a `step.completed` trace with:

```text
status = skipped_runtime_profile
reason = missing_runtime_capability | profile_not_allowed | profile_forbidden
```

This is intentional. A `vps_public` daily run should still finish even when
private browser sources are present in a hybrid contract; the private task is
deferred to Mac/local runtime instead of breaking public collection.

## Export From Source Machine

From the repo:

```bash
cd /path/to/getinformation-codex
python3 scripts/export_runtime_bundle.py \
  --profile portable_pc \
  --output /tmp/getinformation-runtime-$(date -u +%Y%m%dT%H%M%SZ).tar.gz
```

Include cache only when needed:

```bash
python3 scripts/export_runtime_bundle.py \
  --profile portable_pc \
  --include-cache \
  --output /tmp/getinformation-runtime-with-cache.tar.gz
```

If `GETINFO_DATABASE_URL` is set and `pg_dump` is installed, the exporter can include:

```text
runtime/database/postgres.sql
```

To skip Postgres dump:

```bash
python3 scripts/export_runtime_bundle.py \
  --profile portable_pc \
  --no-postgres-dump \
  --output /tmp/getinformation-runtime-no-db.tar.gz
```

## Transfer Bundle

Example with `scp`:

```bash
scp /tmp/getinformation-runtime-*.tar.gz azureuser@<vm-ip>:/tmp/
```

Example with object storage:

```bash
rclone copy /tmp/getinformation-runtime-*.tar.gz getinfo-archive:runtime-bundles/
```

## Prepare Target Machine

Ubuntu/Debian:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl ca-certificates build-essential sqlite3 postgresql-client rclone
sudo mkdir -p /opt/getinformation
sudo chown -R "$USER:$USER" /opt/getinformation
```

Clone or create repo path:

```bash
cd /opt/getinformation
git clone <YOUR_REPO_URL> repo
cd repo
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev,postgres]"
```

Bootstrap target runtime:

```bash
export GETINFO_RUNTIME_PROFILE=vps_public
export GETINFO_HOME=/opt/getinformation
python3 scripts/bootstrap_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
python3 scripts/runtime_readiness.py --profile vps_public --repo-root /opt/getinformation/repo
```

For an Azure Student rebuild or handoff to Atlas, generate a compact handoff
artifact from the target repo:

```bash
python3 scripts/generate_atlas_handoff.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --monthly-cap-usd 10
```

## Import On Target Machine

```bash
cd /opt/getinformation/repo
export GETINFO_RUNTIME_PROFILE=vps_public
export GETINFO_HOME=/opt/getinformation
python3 scripts/import_runtime_bundle.py /tmp/getinformation-runtime-20260611T000000Z.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

Equivalent operator-facing command:

```bash
python3 scripts/restore_runtime.py /tmp/getinformation-runtime-20260611T000000Z.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

Safe production-gate verification, without mutating the current runtime:

```bash
python3 scripts/restore_acceptance.py \
  --bundle /tmp/getinformation-runtime-20260611T000000Z.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

If a Postgres dump exists in the bundle and `GETINFO_DATABASE_URL` points to the target database:

```bash
export GETINFO_DATABASE_URL="postgresql://getinfo:<password>@<host>:5432/getinformation?sslmode=require"
python3 scripts/restore_runtime.py /tmp/getinformation-runtime-20260611T000000Z.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --restore-postgres
```

The import writes:

```text
$GETINFO_HOME/last-import-manifest.json
$GETINFO_HOME/secrets/env/getinformation.env
$GETINFO_HOME/artifacts/deployment/restore-acceptance-<timestamp>.json
```

The generated env file contains only non-secret path/profile values. The
`restore-acceptance` artifact proves that the bundle can be restored on the
target runtime; deployment `production_ready` requires this proof in addition to
having a backup bundle.

Restore acceptance is a content check, not only a file-presence check. It:

- runs SQLite `PRAGMA quick_check`;
- requires the dossier, dossier-evidence, v2 source-document, and exploration
  task schemas;
- counts restored dossiers, dossier evidence, source documents, and exploration
  tasks;
- verifies every restored public original/representation object against the
  SHA-256 stored in the runtime database;
- reports missing optional data separately instead of presenting an incomplete
  restore as healthy.

The acceptance JSON exposes `sqliteIntegrity`,
`publicSourceObjectIntegrity`, `restoredDossierCount`,
`restoredDossierEvidenceCount`, `restoredSourceDocumentCount`, and
`restoredPublicSourceObjectCount`.

## Re-Provision Secrets

Edit:

```bash
nano /opt/getinformation/secrets/env/getinformation.env
chmod 600 /opt/getinformation/secrets/env/getinformation.env
```

Add only what the target should use:

```bash
GETINFO_DATABASE_URL="postgresql://..."
GETINFO_AI_MODE="dynamic"
GETINFO_CPA_API_KEY="..."
GETINFO_CPA_BASE_URL="..."
BRAVE_SEARCH_API_KEY="..."
GETINFO_RCLONE_REMOTE="..."
```

Do not import browser profiles unless you explicitly approve private-source collection on that machine.

## Verify

Run tests:

```bash
. .venv/bin/activate
pytest
```

Run dry contract:

```bash
python3 scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml --dry-run
```

Run deployment doctor:

```bash
python3 scripts/runtime_readiness.py --profile vps_public --repo-root /opt/getinformation/repo
python3 scripts/runtime_doctor.py --profile vps_public --repo-root /opt/getinformation/repo
```

After at least one dry-run, one report render, and one backup, run health mode:

```bash
python3 scripts/runtime_doctor.py --profile vps_public --repo-root /opt/getinformation/repo --include-health
python3 scripts/runtime_health_monitor.py --profile vps_public --repo-root /opt/getinformation/repo --include-health
python3 scripts/notify_latest_report.py --profile vps_public --repo-root /opt/getinformation/repo --allow-no-report
```

For a local Mac runtime, report push can use Notification Center without a
Feishu webhook:

```bash
GETINFO_REPORT_NOTIFY_CHANNEL=macos \
python3 scripts/notify_latest_report.py \
  --profile local_dev \
  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex \
  --webui-url http://127.0.0.1:8765 \
  --force-notify
```

If using managed Postgres, verify the schema init path without exposing the DB URL:

```bash
python3 scripts/init_runtime_db.py --profile vps_public --dry-run
python3 scripts/init_runtime_db.py --profile vps_public
```

Start WebUI manually:

```bash
python3 scripts/run_webui.py --host 127.0.0.1 --port 8765 --project-root /opt/getinformation/repo
```

From local machine:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-ip>
```

Open:

```text
http://127.0.0.1:8765
```

Machine-readable WebUI health endpoints:

```bash
curl -s http://127.0.0.1:8765/api/runtime-doctor | jq .
curl -s http://127.0.0.1:8765/api/ops-feed | jq .
curl -s http://127.0.0.1:8765/api/latest-report | jq .
curl -s http://127.0.0.1:8765/api/goal-loop | jq .
curl -s http://127.0.0.1:8765/api/intelligence-monitor | jq .
curl -s http://127.0.0.1:8765/api/source-monitor | jq .
curl -s http://127.0.0.1:8765/api/deployment-monitor | jq .
curl -s http://127.0.0.1:8765/healthz | jq .
curl -fsS http://127.0.0.1:8765/healthz?include_health=1 | jq .
```

Run the one-shot post-deploy smoke aggregator after WebUI, at least one report,
and at least one backup are available:

```bash
python3 scripts/deployment_acceptance.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --include-secrets-inventory \
  --require-ai-secrets \
  --require-search-secrets \
  --include-health \
  --webui-url http://127.0.0.1:8765 \
  --require-webui
```

For Azure Student deployments, add:

```bash
  --include-cost-guard \
  --azure-region eastus2 \
  --azure-vm-sku Standard_B2ats_v2 \
  --azure-monthly-cap-usd 10
```

It writes:

```text
artifacts/deployment/acceptance-<timestamp>.json
```

Use this JSON as the machine-readable acceptance record for Atlas or any future
VPS migration. It is read-only: it does not start services, run contracts,
change config, or send notifications.

Run the stricter VPS production acceptance once the command is running on the
actual Linux systemd VPS and the WebUI is reachable from that same host:

```bash
python3 scripts/vps_acceptance.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --include-secrets-inventory \
  --require-ai-secrets \
  --require-search-secrets \
  --include-cost-guard \
  --webui-url http://127.0.0.1:8765 \
  --require-webui
```

This writes both production gate artifacts:

```text
/opt/getinformation/artifacts/deployment/vps-acceptance-<timestamp>.json
/opt/getinformation/artifacts/deployment/webui-remote-acceptance-<timestamp>.json
```

The VPS acceptance command intentionally fails on a local Mac or non-systemd
machine. It is the final proof that the runtime is not just simulated locally.

From a local workstation, the preferred one-command flow for a fresh or newly
rebuilt VPS is `remote_vps_deploy.py`. It uploads the selected portable runtime
bundle, bootstraps the remote repo/runtime, runs strict VPS acceptance, fetches
the exact VPS/WebUI proof artifacts, and writes one local deploy receipt:

```bash
cd /path/to/getinformation-codex
python3 scripts/remote_vps_deploy.py \
  --host azureuser@<vm-ip> \
  --ssh-key ~/.ssh/getinfo_azure_ed25519 \
  --bundle backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz \
  --repo-url <YOUR_REPO_URL> \
  --local-profile local_dev \
  --repo-root /path/to/getinformation-codex
```

Use the split commands only for debugging or when the VPS is already bootstrapped.
To bootstrap without final acceptance:

```bash
python3 scripts/remote_vps_bootstrap.py \
  --host azureuser@<vm-ip> \
  --ssh-key ~/.ssh/getinfo_azure_ed25519 \
  --bundle backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz \
  --repo-url <YOUR_REPO_URL> \
  --local-profile local_dev \
  --repo-root /path/to/getinformation-codex
```

To re-run strict acceptance against an already prepared VPS:

```bash
python3 scripts/remote_vps_acceptance.py \
  --host azureuser@<vm-ip> \
  --ssh-key ~/.ssh/getinfo_azure_ed25519 \
  --local-profile local_dev \
  --repo-root /path/to/getinformation-codex
```

The deploy command:

```text
1. SSHes into the VPS, creates `/opt/getinformation/incoming`, uploads the
   selected runtime bundle, clones or updates the repo, creates `.venv`, installs
   the package, runs `scripts/bootstrap_runtime.py`, and verifies the uploaded
   bundle with `scripts/restore_acceptance.py`.
2. Runs a remote acceptance preflight:
   repo exists, `scripts/vps_acceptance.py` is callable,
   `scripts/webui_remote_acceptance.py` is callable, and
   `/opt/getinformation/artifacts/deployment` is writable.
3. Runs `scripts/vps_acceptance.py` on the real Linux systemd host.
4. Fetches the exact `artifactPath` values returned by the remote run
   (`vps-acceptance-*.json` and `webui-remote-acceptance-*.json`), with the
   older deployment glob used only as a fallback when a remote payload omits
   explicit paths.
5. Imports only validated `vps_public` pass artifacts into the local runtime.
6. Writes `artifacts/deployment/remote-vps-bootstrap-<timestamp>.json`,
   `artifacts/deployment/remote-vps-acceptance-<timestamp>.json`, and
   `artifacts/deployment/remote-vps-deploy-<timestamp>.json`.

### macOS source snapshot hygiene

When a dirty worktree snapshot must be transferred from macOS instead of a
committed Git revision, disable AppleDouble metadata and exclude Finder files:

```bash
COPYFILE_DISABLE=1 tar \
  --no-xattrs \
  --exclude='._*' \
  --exclude='.DS_Store' \
  ... \
  -czf getinformation-source-snapshot.tgz .
```

Before activation on Linux, list the archive and reject it if any `._*` or
`.DS_Store` path remains. These are macOS resource-fork sidecars, not project
source; Python can otherwise discover the `._*.py` entries and fail with null
bytes during compile or test collection.
```

The goal-loop production gate requires the remote acceptance receipt in addition
to the imported `vps-acceptance-*.json` and
`webui-remote-acceptance-*.json` artifacts. A `remote-vps-deploy` receipt is a
convenient top-level run record, but it is production proof only when its nested
acceptance result is `status=pass` and the imported VPS/WebUI artifacts are
present. A hand-written or manually copied `vps-acceptance` file is not enough
because the remote receipt records preflight status, remote command status,
imported artifact count, and exact remote artifact sources.

If preflight fails, the command does not run full acceptance or fetch artifacts.
It still writes a local `remote-vps-acceptance-<timestamp>.json` receipt with the
preflight stderr so the WebUI Deployment Monitor can show the exact blocker.
When the remote repo or scripts are missing, that failed receipt also includes
`remediation.kind=remote_bootstrap_required` and bootstrap command templates for
creating `/opt/getinformation`, cloning the repo, creating the virtualenv,
running `scripts/bootstrap_runtime.py`, uploading a runtime bundle, running
`scripts/restore_acceptance.py`, and rerunning `scripts/vps_acceptance.py`.
The receipt also includes `localBootstrapCommand`, which points at
`scripts/remote_vps_bootstrap.py` for a one-command local repair flow.
Those commands are guidance only; they do not count as production proof until
`scripts/remote_vps_deploy.py` or `scripts/remote_vps_acceptance.py` is rerun and
returns `status=pass` for the nested remote acceptance.
`--skip-preflight` exists for emergency debugging only; do not use it for final
production proof.

If you are testing before secrets are fully provisioned, pass explicit relaxations
instead of editing the production acceptance script:

```bash
python3 scripts/remote_vps_acceptance.py \
  --host azureuser@<vm-ip> \
  --ssh-key ~/.ssh/getinfo_azure_ed25519 \
  --no-require-ai-secrets \
  --no-require-search-secrets \
  --no-cost-guard
```

Those relaxed runs are useful for debugging, but they should not be treated as
final production acceptance.

To copy only the final acceptance evidence back to a local workstation, first
download the deployment artifact directory or a runtime bundle. Then run:

```bash
cd /path/to/getinformation-codex
python3 scripts/import_acceptance_artifacts.py /path/to/vps/artifacts/deployment \
  --profile local_dev \
  --repo-root /path/to/getinformation-codex
```

The importer accepts either a directory or `.tar.gz` bundle, validates only
`vps-acceptance-*.json` and `webui-remote-acceptance-*.json`, rejects unsafe tar
members, rejects non-`vps_public` or failing artifacts, and writes:

```text
artifacts/deployment/acceptance-import-<timestamp>.json
```

This narrow import path is useful when you want the local goal dashboard to
show the VPS/WebUI production proof without restoring a full runtime backup.

Use:

```text
/api/runtime-doctor
  Full deployment + runtime-health JSON for Atlas, WebUI, and troubleshooting.

/api/ops-feed
  Recent runtime health and report-notification artifacts.

/api/latest-report
  Latest/featured report metadata. Add `?include_body=1` only over a private SSH
  tunnel or trusted private network because it returns the full Markdown body.

/api/goal-loop
  Current private research OS goal-loop progress, including every major
  dimension, current status, target status, missing evidence, and latest
  progress/scoreboard artifact paths.

/api/intelligence-monitor
  Agent trace and graph-change monitor. It summarizes `ai-agents.jsonl`,
  `agent-quality-loop.jsonl`, `expert-lens-debate.json`, plus person/entity edge
  changes from the current runtime SQLite or latest run capsule.

/api/source-monitor
  Source coverage and collector health monitor. It summarizes the latest
  `source-coverage.json`, source registry counts, `source_health`, failed
  sources, and recent failed contract/collector steps.

/api/deployment-monitor
  Readiness, post-deploy, local acceptance, VPS acceptance, remote WebUI
  acceptance, remote acceptance runner, cost guard, secrets-inventory, and
  deployment/WebUI production gate gaps from the goal-loop. Missing production
  gates include a safe remediation command template so Atlas or an operator can
  run the next acceptance step without opening raw JSON.
  artifact summary. Missing `vps_public` artifacts stay visible as `missing`
  until a real Linux VPS run imports them.

/healthz
  Lightweight deployment/liveness probe.

/healthz?include_health=1
  Strict probe for ongoing runtime readiness; returns HTTP 503 when state DB,
  latest run trace/capsule, report, or backup bundle is missing.

scripts/runtime_health_monitor.py
  Systemd-friendly monitor that writes `artifacts/health/health-*.json` and
  sends a Feishu failure notification when `FEISHU_WEBHOOK_URL` is configured.
  Repeated identical failures are suppressed for 6 hours by default; use
  `--force-notify` for manual re-send.

scripts/notify_latest_report.py
  Systemd-friendly report pointer notifier. It writes
  `artifacts/notifications/report-*.json` and sends a short Feishu message when
  `FEISHU_WEBHOOK_URL` is configured. It does not push the full private report
  body. The same unchanged report is sent only once unless `--force-notify` is
  used.

scripts/runtime_readiness.py
  Machine-level preflight for portable deployment targets. It checks profile
  resolution, Python version, required commands, writable runtime directories,
  and `secrets/env/getinformation.env` permissions, then writes
  `artifacts/readiness/runtime-readiness-*.json`. Use `--require-rclone` or
  `--require-postgres-client` when those tools are part of the target setup.

scripts/runtime_secrets_inventory.py
  Redacted secret inventory. It records only secret key names, presence, source,
  and missing required groups under `artifacts/security/secrets-inventory-*.json`.
  It never writes secret values.

scripts/post_deploy_smoke.py
  Operator/Atlas acceptance runner. It combines deployment doctor, strict health
  mode, WebUI API checks, latest-report metadata, and healthz into one
  `artifacts/deployment/post-deploy-*.json` result.

scripts/deployment_acceptance.py
  Preferred final acceptance command. It runs `runtime_readiness.py`,
  optional redacted secrets inventory, optional Azure Student cost guard,
  `runtime_doctor.py`, and `post_deploy_smoke.py`, then writes
  `artifacts/deployment/acceptance-*.json` with the status and artifact path for
  each stage.

The WebUI dashboard has two operational panels:

```text
Runtime Doctor
  deployment + runtime-health checks

Goal Loop
  production-readiness progress across deployment, WebUI, collectors, source
  documents, deep research, invention, expert lens, experiments, and evolution.

Agent Traces
  recent dynamic agent calls, quality-loop reviews, skipped/missing-key events,
  and expert-lens debate artifacts.

Graph Changes
  recent person/person and entity/entity edges from the current runtime DB or
  latest run capsule, including relationship type and confidence.

Source Monitor
  latest source-coverage artifact, source registry counts, source health,
  failed sources, and recent failed collector/contract steps.

Ops Feed
  recent health monitor and report notification artifacts, including
  sent/skipped_duplicate/skipped_cooldown states
```
```

## Enable Systemd

Only after dry-run works:

```bash
python3 scripts/install_systemd_units.py --profile vps_public --repo-root /opt/getinformation/repo
sudo cp /opt/getinformation/systemd-rendered/*.service /opt/getinformation/systemd-rendered/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now getinfo-webui.service
sudo systemctl enable --now getinfo-health.timer
sudo systemctl enable --now getinfo-rapid.timer
```

Enable the heavy intelligence loops after the first dry-run and WebUI check:

```bash
sudo systemctl enable --now getinfo-daily-heavy.timer
sudo systemctl enable --now getinfo-exploration.timer
sudo systemctl enable --now getinfo-experiments.timer
sudo systemctl enable --now getinfo-backup.timer
sudo systemctl enable --now getinfo-daily.timer
sudo systemctl enable --now getinfo-weekly.timer
```

The rendered service files inject non-secret runtime continuity variables such as:

```text
GETINFO_RUNTIME_PROFILE
GETINFO_HOME
GETINFO_REPO
GETINFO_RUNTIME_STATE_DB
```

Do not place `GETINFO_DATABASE_URL`, model API keys, browser cookies, or Codex
auth files directly in unit files. Keep secrets only in:

```text
/opt/getinformation/secrets/env/getinformation.env
```

## Runtime Backup

The production backup path uses the same portable bundle format as manual
migration:

```bash
python3 scripts/backup_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
```

It writes:

```text
/opt/getinformation/backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz
```

The bundle includes config, contracts, docs, systemd templates, run artifacts,
reports, and `runtime/database/runtime.sqlite` when present. If
`GETINFO_DATABASE_URL` is set and `pg_dump` exists, it also includes a Postgres
dump. Secrets, browser profiles, Codex auth, and API keys are excluded.

If `GETINFO_RCLONE_REMOTE` is configured in the protected env file, the backup
runner copies the bundle to:

```text
<GETINFO_RCLONE_REMOTE>/runtime-bundles
```

Enable daily backup with:

```bash
sudo systemctl enable --now getinfo-backup.timer
```

## Migration Checklist

- [ ] Source machine exported bundle.
- [ ] Bundle contains `manifest.json`.
- [ ] Bundle does not contain `secrets`, API keys, auth files, or browser cookies.
- [ ] Target machine bootstrapped runtime profile.
- [ ] Target env file manually re-provisioned with secrets.
- [ ] Postgres restored or SQLite/artifacts mode selected.
- [ ] `scripts/restore_acceptance.py --bundle <bundle> --profile vps_public --repo-root /opt/getinformation/repo` writes `artifacts/deployment/restore-acceptance-*.json` with `status=pass` and `restoreMode=portable_runtime_bundle` after restoring into an ephemeral verifier runtime.
- [ ] `scripts/runtime_readiness.py --profile vps_public` passes and writes `artifacts/readiness/runtime-readiness-*.json`.
- [ ] `scripts/runtime_secrets_inventory.py --profile vps_public --require-ai --require-search` writes redacted `artifacts/security/secrets-inventory-*.json`.
- [ ] Azure Student only: `scripts/azure_student_cost_guard.py --profile vps_public --monthly-cap-usd 10` writes `artifacts/deployment/azure-cost-*.json`.
- [ ] `scripts/runtime_doctor.py --profile vps_public` passes.
- [ ] `scripts/runtime_doctor.py --profile vps_public --include-health` passes after first run/report/backup.
- [ ] `scripts/runtime_health_monitor.py --profile vps_public --include-health` writes `artifacts/health/health-*.json`.
- [ ] `artifacts/health/health-monitor-state.json` exists after a failed notification.
- [ ] With `FEISHU_WEBHOOK_URL` configured on VPS, or `GETINFO_REPORT_NOTIFY_CHANNEL=macos` configured on local Mac, `scripts/notify_latest_report.py --profile <profile> --webui-url http://127.0.0.1:8765 --force-notify` writes `artifacts/notifications/report-*.json` with `notification.status=sent`.
- [ ] `artifacts/notifications/report-notifier-state.json` exists after a report is sent; this is part of the deployment production gate.
- [ ] `scripts/deployment_acceptance.py --profile vps_public --include-health --webui-url http://127.0.0.1:8765 --require-webui` writes `artifacts/deployment/acceptance-*.json`.
- [ ] On the actual Linux systemd VPS, `scripts/vps_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --require-webui` writes `artifacts/deployment/vps-acceptance-*.json`.
- [ ] The same VPS command writes `artifacts/deployment/webui-remote-acceptance-*.json`.
- [ ] Local workstation runs `scripts/remote_vps_deploy.py --host <user@host> --ssh-key <key> --bundle <bundle> --repo-url <repo> --local-profile local_dev`, bootstraps the VPS when needed, imports the VPS/WebUI artifacts, and writes `artifacts/deployment/remote-vps-deploy-*.json`.
- [ ] The nested remote acceptance receipt has `status=pass`, `preflight.status=pass`, `remote.status=pass`, and `import.importedCount >= 2`.
- [ ] Imported `artifacts/deployment/vps-acceptance-*.json` and `artifacts/deployment/webui-remote-acceptance-*.json` both have `status=pass` and `profile=vps_public`.
- [ ] Manual `scripts/import_acceptance_artifacts.py` import is used only for debugging or recovery, not as the final production gate.
- [ ] `/api/runtime-doctor` returns JSON through the local WebUI.
- [ ] `/api/ops-feed` returns recent operational events through the local WebUI.
- [ ] `/api/latest-report` returns report metadata without body by default.
- [ ] `/healthz?include_health=1` returns HTTP 200 after first run/report/backup.
- [ ] `pytest` passes.
- [ ] Dry-run contract passes.
- [ ] WebUI reachable through SSH tunnel.
- [ ] systemd timers enabled only after verification.

## Troubleshooting

If imports restore files into the wrong place:

```bash
python3 - <<'PY'
from getinfo.runtime.profile import resolve_runtime_profile
p = resolve_runtime_profile(repo_root='/opt/getinformation/repo')
print(p)
print(p.paths)
PY
```

If WebUI shows no runs:

```bash
echo "$GETINFO_ARTIFACT_ROOT"
find /opt/getinformation/artifacts/runs -maxdepth 3 -name run.sqlite -o -name summary.json
```

If Postgres restore fails:

```bash
psql "$GETINFO_DATABASE_URL" -c 'select version();'
```

If AI workers fail:

```bash
grep GETINFO_AI_MODE /opt/getinformation/secrets/env/getinformation.env
grep GETINFO_CPA /opt/getinformation/secrets/env/getinformation.env
```

If private sources are accidentally enabled on VPS:

```text
Set GETINFO_RUNTIME_PROFILE=vps_public.
Do not copy browser profiles.
Disable private/local contracts until explicitly approved.
```
