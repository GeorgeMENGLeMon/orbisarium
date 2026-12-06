# Azure Student Deployment Report for Atlas

Date: 2026-06-12
Project: GetInformation
Target executor: Atlas / ChatGPT Agent Mode operating in Azure Portal
Target subscription: Azure for Students
Primary goal: run GetInformation as a portable always-on public intelligence runtime with database, WebUI, scheduled reports, health checks, and backups.

## 1. Executive Recommendation

Use Azure Student as a low-cost public runtime, not as the only permanent home of the system.

Recommended first deployment:

```text
Azure for Students
-> East US 2
-> one low-cost/free-service-eligible Ubuntu VM
-> managed PostgreSQL Flexible Server B1MS only if free-service eligible
-> Azure Blob Storage LRS for backup bundles and reports
-> WebUI bound to 127.0.0.1 and accessed through SSH tunnel
-> private browser/login collectors stay on the Mac
```

Best first choice:

```text
VM: Standard_B2ats_v2 or Standard_B2pts_v2 if Azure Portal shows free-service coverage
DB: Azure Database for PostgreSQL Flexible Server B1MS if Azure Portal shows free-service coverage
Disk: 64 GiB Standard SSD LRS, prefer free P6 allowance if shown
Storage: LRS hot blob container for small backup/report archive
Region: East US 2 unless the free SKUs are unavailable there
```

If the Portal estimate is above `USD 10/month`, Atlas must stop and ask before creating resources.

## 2. Atlas Execution Prompt

Give Atlas this exact operating instruction:

```text
You are creating a low-cost Azure for Students deployment for the GetInformation system.

Use cost-first defaults.

Create only the minimal resources needed:
- Resource group: rg-getinformation-student-prod
- Region: East US 2 unless the free-service eligible SKUs are unavailable there
- One Ubuntu 24.04 LTS VM
- One VNet, subnet, and NSG
- One public IPv4 only if direct SSH is needed
- One Azure Storage Account LRS with blob containers for backups/artifacts/reports
- One PostgreSQL Flexible Server B1MS only if the Portal confirms it is covered by free-service allowance or estimated cost remains under the user's cap

Do not create:
- AKS
- Azure Bastion
- NAT Gateway
- Load Balancer
- Application Gateway
- GPU VM
- Windows VM
- Premium disks
- General Purpose or Memory Optimized PostgreSQL
- Public WebUI
- Public PostgreSQL access

Before creating resources:
1. Confirm the subscription is Azure for Students and active.
2. Confirm remaining credit or explain if the Credits page is empty.
3. Open Azure Pricing Calculator or Portal estimate.
4. Verify whether the chosen VM, PostgreSQL B1MS, disk, and blob storage are covered by free-service meters.
5. Show the estimated monthly cost.
6. Stop and ask if the estimate is above USD 10/month or any resource is not clearly low-cost.

Network security:
- Allow SSH 22/tcp only from the user's current public IP.
- Do not expose ports 5432, 8000, 8765, or any dashboard port to the public internet.
- WebUI access must be through SSH tunnel:
  ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>

Budget:
- Create monthly budget alerts at USD 4, 6, 8, and 10, or 50%, 75%, 90%, and 100% of the chosen monthly cap.
- Use the user's Azure account email for budget notifications.

Tags:
- project=getinformation
- owner=mengqingliu
- env=student-prod
- cost_profile=student-low-cost
- runtime=vps_public

After VM creation:
- Install Ubuntu dependencies.
- Clone the GetInformation repo under /opt/getinformation/repo.
- Create /opt/getinformation/data, /opt/getinformation/secrets, and /opt/getinformation/backups.
- Put secrets only under /opt/getinformation/secrets/env/getinformation.env.
- Do not write API keys into git, artifacts, logs, screenshots, or reports.
- Bootstrap the runtime with profile vps_public.
- Install systemd timers/services for daily-heavy, exploration, experiments, WebUI, health checks, and backups.
- Run runtime readiness before enabling timers.
- Install report notification timer so the latest report can be pushed to Feishu when FEISHU_WEBHOOK_URL is configured.
- Run runtime doctor and show the output.
- Run the post-deploy smoke runner and show the resulting `artifacts/deployment/post-deploy-*.json`.
```

If Atlas needs a short machine-readable handoff instead of this full report,
generate it from the repo:

```bash
python scripts/generate_atlas_handoff.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --vm-sku Standard_B2ats_v2 \
  --monthly-cap-usd 10
```

The command writes:

```text
artifacts/deployment/atlas-handoff-*.json
artifacts/deployment/atlas-handoff-*.md
```

Use the Markdown version for a compact human-readable Atlas prompt, and the JSON
version when an agent needs structured resource names, hard stops, commands,
forbidden resources, and acceptance checks.

## 3. Official Benefits and References to Verify

Atlas must verify these in the Azure Portal because student subscriptions, free-service meters, regions, and quotas can vary.

Official pages to use:

- Azure for Students: https://azure.microsoft.com/free/students
- Azure for Students offer details: https://azure.microsoft.com/pricing/offers/ms-azr-0170p
- Azure free services: https://azure.microsoft.com/pricing/free-services
- Azure Pricing Calculator: https://azure.microsoft.com/pricing/calculator
- Azure Retail Prices API: https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices
- Cost Management budgets: https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets
- PostgreSQL Flexible Server pricing: https://azure.microsoft.com/pricing/details/postgresql/flexible-server
- Linux VM pricing: https://azure.microsoft.com/pricing/details/virtual-machines/linux
- Public IP pricing: https://azure.microsoft.com/pricing/details/ip-addresses

Benefits to check:

```text
Azure for Students credit:
  USD 100 credit, normally valid for 12 months.

Free-service candidates:
  Linux burstable VM hours for selected B-series SKUs.
  PostgreSQL Flexible Server B1MS allowance.
  Small managed disk allowance.
  Small Blob Storage allowance.
  Cost Management budgets/alerts.
```

Important: if the Portal or Cost Management page shows no credit balance, Atlas should not assume the credit is missing. It should check subscription type, offer details, and current cost/usage. If ambiguity remains, ask before creating paid resources.

## 4. Price Snapshot

Source: Azure Retail Prices API queried on 2026-06-12 for `eastus2`. These prices are planning inputs, not a contract. Portal estimate is authoritative.

Assume `730 hours/month`.

| Resource | Retail price | Approx monthly cost |
| --- | ---: | ---: |
| Linux VM `Standard_B2pts_v2` | `USD 0.0084/hour` | `USD 6.13/month` |
| Linux VM `Standard_B2ats_v2` | `USD 0.0094/hour` | `USD 6.86/month` |
| Linux VM `Standard_B1s` | `USD 0.0104/hour` | `USD 7.59/month` |
| Linux VM `Standard_B1ms` | `USD 0.0208/hour` | `USD 15.18/month` |
| Linux VM `Standard_B2s` | `USD 0.0416/hour` | `USD 30.37/month` |
| PostgreSQL Flexible Server B1MS compute | `USD 0.017/hour` | `USD 12.41/month` |
| Standard SSD E4 LRS disk | `USD 2.40/month` | `USD 2.40/month` |
| Standard SSD E6 LRS disk | `USD 4.80/month` | `USD 4.80/month` |
| Standard SSD E10 LRS disk | `USD 9.60/month` | `USD 9.60/month` |
| Standard static public IPv4 | `USD 0.005/hour` | `USD 3.65/month` |
| Blob Hot LRS storage | about `USD 0.0184/GB/month` | `20 GB ~= USD 0.37/month` |

Key reading:

- If the free-service meters apply, the VM and PostgreSQL rows may be effectively `USD 0` within allowance.
- If free-service meters do not apply, even a small managed database can double the monthly cost.
- Public IPv4 is small in absolute terms but large relative to a student budget.

## 5. Sustainability Judgment

### Plan A: free-service optimized, recommended

```text
VM: B2ats_v2 or B2pts_v2 under free allowance
DB: PostgreSQL Flexible Server B1MS under free allowance
Disk: 64 GiB Standard SSD under free or low-cost disk allowance
Storage: Blob LRS hot, initially under 5-20 GB
Public IP: one Standard IPv4, or avoid it with Tailscale/Cloudflare Tunnel later
```

Estimated monthly cost:

```text
USD 0 - 6/month
```

Sustainability:

```text
Good. Should fit comfortably within USD 100/year if artifacts/media are kept lean.
```

### Plan B: VM free, managed DB not free

```text
VM: free-service eligible B2ats/B2pts
DB: local PostgreSQL on VM or SQLite-first mode
Disk: 64 GiB
```

Estimated monthly cost:

```text
USD 4 - 10/month
```

Sustainability:

```text
Usually acceptable. Prefer this over paying for managed PostgreSQL if credit is tight.
```

### Plan C: nothing free except credit

```text
VM: B2ats_v2 or B2pts_v2 if available and Linux-compatible
DB: SQLite-first or local PostgreSQL
Disk: 64 GiB
Public IP: one
```

Estimated monthly cost:

```text
USD 12 - 18/month
```

Sustainability:

```text
Good for a pilot, not guaranteed for a full year under USD 100.
```

### Plan D: practical but not student-sustainable

```text
VM: B1ms or B2s
DB: managed PostgreSQL if not free
Disk: 64-128 GiB
```

Estimated monthly cost:

```text
USD 25 - 45/month
```

Sustainability:

```text
Technically comfortable, but not a one-year student-credit plan.
Only use for short backfills or if you accept spending beyond the student credit.
```

## 6. Region Decision

Default:

```text
East US 2
```

Why:

- Cost-first.
- Broad SKU availability.
- Latency is not critical for background collection and report generation.

Fallback regions if required SKUs are unavailable:

```text
West US 3
Central US
South Central US
Japan East
Southeast Asia
```

Decision rule:

```text
Choose the cheapest region where the free-service VM and PostgreSQL SKUs are both available.
Do not choose a closer region if it materially raises monthly cost.
```

## 7. Azure Resources to Create

### Resource group

```text
Name: rg-getinformation-student-prod
Region: East US 2
```

Tags:

```text
project=getinformation
owner=mengqingliu
env=student-prod
cost_profile=student-low-cost
runtime=vps_public
```

### Network

```text
VNet: vnet-getinfo-student
Address space: 10.42.0.0/16
Subnet: subnet-runtime
Subnet CIDR: 10.42.1.0/24
NSG: nsg-getinfo-runtime
```

Inbound NSG:

```text
Allow SSH 22/tcp from user's current public IP only.
Deny all other inbound.
```

Do not expose:

```text
5432 PostgreSQL
8765 WebUI
8000 app/API
```

### VM

Preferred if free-service eligible:

```text
Name: vm-getinfo-student-01
Image: Ubuntu Server 24.04 LTS
Size: Standard_B2ats_v2 first, Standard_B2pts_v2 second
Username: azureuser
Auth: SSH public key only
OS disk: 64 GiB Standard SSD LRS
Data disk: skip initially, or add 64 GiB Standard SSD only if Portal estimate remains low
Auto-shutdown: disabled for always-on runtime
```

Fallback:

```text
Standard_B1s for minimum-cost public runtime.
Standard_B1ms only if Portal estimate is acceptable or free/credit headroom is confirmed.
Standard_B2s only for temporary heavy backfill, not always-on student mode.
```

VM sizing reality:

```text
B2ats/B2pts/B1s class:
  good for collectors, SQLite, WebUI, scheduled jobs
  not good for browser automation or local model inference

B1ms/B2s:
  more comfortable for local Postgres and heavier analysis
  usually not sustainable if charged normally
```

### Database

Preferred if free-service eligible:

```text
Service: Azure Database for PostgreSQL Flexible Server
Name: pg-getinfo-student-01
Tier: Burstable
SKU: B1MS
Storage: 32 GiB
Backup retention: 7 days
High availability: off
Database: getinformation
Admin user: getinfo_admin
Network: private access in the VNet if simple and cost-neutral
```

If private access is too complex or risks extra resources:

```text
Use local PostgreSQL on the VM or SQLite-first mode.
Do not expose PostgreSQL to the public internet.
```

Database decision rule:

```text
Use managed PostgreSQL only if the Portal estimate is free/low-cost.
Otherwise start with SQLite + JSONL + runtime bundles, then migrate later.
```

### Storage and backups

```text
Storage account: stgetinfostudent<random>
Region: same as VM
Redundancy: LRS
Access tier: Hot initially
Containers:
  backups
  artifacts
  reports
  media
Public access: disabled
Lifecycle:
  keep daily backup bundles for 30 days
  keep weekly bundles for 90 days
  move older artifacts to cool/archive later only after testing restore
```

Do not upload:

```text
API keys
~/.codex/auth.json
browser cookies
Zhihu login profiles
private screenshots unless explicitly approved
```

## 8. What You Need to Provide to Atlas

### 1. Cost preference

Use:

```text
Priority: cost over latency.
Default region: East US 2.
```

### 2. Current public IP

Run on your Mac:

```bash
curl -4 https://ifconfig.me
```

Alternative:

```bash
dig +short myip.opendns.com @resolver1.opendns.com
```

Give this IP to Atlas so NSG only allows SSH from you.

### 3. SSH public key

List existing public keys:

```bash
ls -la ~/.ssh/*.pub
```

Show the default ed25519 public key:

```bash
cat ~/.ssh/id_ed25519.pub
```

If you want a dedicated Azure key:

```bash
ssh-keygen -t ed25519 -C "getinformation-azure-student" -f ~/.ssh/getinformation_azure_ed25519
cat ~/.ssh/getinformation_azure_ed25519.pub
```

You can reuse the public key from an existing VPS. It is safe to share the `.pub` file. The private key without `.pub` must never be pasted into chat, repo, logs, or screenshots.

### 4. Confirmation

Atlas should ask you to confirm before creating anything paid:

```text
I approve creating the listed low-cost Azure resources if estimated monthly cost is <= USD 10.
If the estimate is above USD 10/month, stop and ask.
```

## 9. Runtime Layout on the VM

Create this layout:

```text
/opt/getinformation/
  repo/                         # git clone
  data/
    runtime.sqlite
    postgres/                   # only if local Postgres is used
    runs/
    cache/
  artifacts/
    runs/
    reports/
    media/
    agent-shared-context/
    agent-dispatch/
    agent-review/
  secrets/
    env/
      getinformation.env
    rclone/
  backups/
    runtime-bundles/
```

Ownership:

```bash
sudo mkdir -p /opt/getinformation/{repo,data,artifacts,secrets/env,secrets/rclone,backups/runtime-bundles}
sudo chown -R azureuser:azureuser /opt/getinformation
chmod 700 /opt/getinformation/secrets
chmod 700 /opt/getinformation/secrets/env
```

## 10. What to Upload or Clone

Preferred:

```text
Clone the git repo on the VM.
Do not copy local `.secrets`, `.env`, browser profiles, or Codex auth files.
```

Minimum files needed from the repo:

```text
src/
scripts/
contracts/
config/
systemd/
docs/
harness/
.codex/skills/       # repo-local skills only, no secrets
AGENTS.md
pyproject.toml or requirements files
```

Data migration:

```text
Use runtime bundles, not random folder copies.
Export from Mac or DigitalOcean:
  scripts/export_runtime_bundle.py

Restore on Azure:
  scripts/import_runtime_bundle.py
  scripts/restore_runtime.py
  scripts/restore_acceptance.py --bundle <bundle>
```

Private local collectors:

```text
Zhihu/browser-login/private feed collectors stay on Mac.
They may export sanitized capsules or summaries to Azure later.
Do not upload browser cookies or logged-in profiles to Azure by default.
```

## 11. Environment Variables

Create:

```text
/opt/getinformation/secrets/env/getinformation.env
```

Template:

```bash
GETINFO_HOME=/opt/getinformation
GETINFO_RUNTIME_PROFILE=vps_public
GETINFO_RUNTIME_STATE_DB=/opt/getinformation/data/runtime.sqlite

# Database
GETINFO_DATABASE_URL=postgresql://getinfo_admin:<password>@<host>:5432/getinformation?sslmode=require
# If SQLite-first:
# GETINFO_DATABASE_URL=sqlite:////opt/getinformation/data/runtime.sqlite

# Search / source APIs
BRAVE_SEARCH_API_KEY=
RSSHUB_BASE_URL=

# CPA / ChatGPT-compatible high reasoning models
CPA_API_KEY=
CPA_BASE_URL=
GETINFO_CPA_MODEL=
GETINFO_CPA_API_STYLE=auto

# Vertex / Gemini optional
GOOGLE_APPLICATION_CREDENTIALS=
GOOGLE_CLOUD_PROJECT=
GOOGLE_CLOUD_LOCATION=us-central1
GETINFO_GEMINI_MODEL=

# Notifications optional
FEISHU_WEBHOOK_URL=
EMAIL_REPORT_TO=
GETINFO_WEBUI_PUBLIC_URL=

# Backups
RCLONE_CONFIG=/opt/getinformation/secrets/rclone/rclone.conf
GETINFO_BACKUP_REMOTE=azure:getinformation-backups
```

Rules:

```text
Never commit this file.
Never upload this file to Blob.
Never include secret values in runtime doctor, WebUI, reports, or artifacts.
```

## 12. Install and Bootstrap Commands

Atlas can run these after VM creation.

```bash
sudo apt-get update
sudo apt-get install -y \
  git curl ca-certificates build-essential python3 python3-venv python3-pip \
  sqlite3 postgresql-client rclone jq unzip ufw
```

Clone:

```bash
cd /opt/getinformation
git clone <YOUR_REPO_URL> repo
cd /opt/getinformation/repo
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e . pytest
```

Bootstrap:

```bash
set -a
source /opt/getinformation/secrets/env/getinformation.env
set +a

python scripts/bootstrap_runtime.py --profile vps_public
python scripts/runtime_readiness.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --require-rclone \
  --require-postgres-client
python scripts/azure_student_cost_guard.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --region eastus2 \
  --vm-sku Standard_B2ats_v2 \
  --disk-gib 64 \
  --blob-gib 20 \
  --monthly-cap-usd 10
python scripts/init_runtime_db.py
python scripts/runtime_doctor.py
```

Systemd:

```bash
python scripts/install_systemd_units.py --profile vps_public
sudo systemctl daemon-reload
sudo systemctl enable --now getinfo-webui.service
sudo systemctl enable --now getinfo-daily-heavy.timer
sudo systemctl enable --now getinfo-exploration.timer
sudo systemctl enable --now getinfo-experiments.timer
sudo systemctl enable --now getinfo-backup.timer
sudo systemctl enable --now getinfo-report-push.timer
```

Health:

```bash
systemctl status getinfo-webui.service
systemctl list-timers 'getinfo-*'
python scripts/runtime_health_monitor.py --profile vps_public --repo-root /opt/getinformation/repo --include-health
python scripts/notify_latest_report.py --profile vps_public --repo-root /opt/getinformation/repo --allow-no-report
curl -s http://127.0.0.1:8765/api/runtime-doctor | jq .
curl -s http://127.0.0.1:8765/api/ops-feed | jq .
curl -s http://127.0.0.1:8765/api/latest-report | jq .
curl -s http://127.0.0.1:8765/healthz | jq .
curl -fsS http://127.0.0.1:8765/healthz?include_health=1 | jq .
python scripts/deployment_acceptance.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --require-rclone \
  --require-postgres-client \
  --include-secrets-inventory \
  --require-ai-secrets \
  --require-search-secrets \
  --include-cost-guard \
  --azure-region eastus2 \
  --azure-vm-sku Standard_B2ats_v2 \
  --azure-disk-gib 64 \
  --azure-blob-gib 20 \
  --azure-monthly-cap-usd 10 \
  --include-health \
  --webui-url http://127.0.0.1:8765 \
  --require-webui
```

Endpoint behavior:

```text
/api/runtime-doctor
  Always returns the full machine-readable deployment + health report as JSON.
  Intended for Atlas, WebUI, troubleshooting, and richer status displays.

/api/ops-feed
  Returns recent runtime health and report-notification artifacts as JSON.

/api/latest-report
  Returns latest/featured report metadata as JSON without the report body.
  Use /api/latest-report?include_body=1 only over a private SSH tunnel or trusted
  private network because it returns the full private report Markdown body.

/healthz
  Lightweight liveness/deployment probe.
  Returns HTTP 200 when deployment checks pass.

/healthz?include_health=1
  Strict health probe.
  Returns HTTP 503 when runtime state, latest run trace/capsule, report, or backup bundle is missing.

scripts/runtime_health_monitor.py
  Runs the same strict doctor check from systemd, writes a JSON artifact under
  artifacts/health, and optionally sends a Feishu failure notification when
  FEISHU_WEBHOOK_URL is configured. Repeated identical failures are suppressed
  for 6 hours by default; use --force-notify for a manual re-send.

scripts/notify_latest_report.py
  Finds the latest Markdown report, writes artifacts/notifications/report-*.json,
  and optionally sends a short Feishu pointer to the report and WebUI. It does
  not send the full private report body. The same unchanged report is sent only
  once unless --force-notify is used.

scripts/runtime_readiness.py
  Machine-level preflight for Azure/VPS/portable PC deployments. It checks the
  active runtime profile, Python version, required commands, writable runtime
  paths, and secret env-file permissions, then writes
  artifacts/readiness/runtime-readiness-*.json. It should run before enabling
  systemd timers. It does not inspect or print secret values.

scripts/azure_student_cost_guard.py
  Azure Student retail-price guardrail. It estimates selected VM, optional
  managed PostgreSQL, public IP, disk, and blob storage line items, then writes
  artifacts/deployment/azure-cost-*.json. It does not replace the Azure Portal
  estimate and does not assume student free-service meters. If it fails but the
  Portal clearly shows free-service coverage, record the Portal estimate as the
  authoritative source before proceeding.

scripts/runtime_secrets_inventory.py
  Redacted secret inventory for deployment readiness. It records only key names,
  presence, source location, and missing required groups under
  artifacts/security/secrets-inventory-*.json. It never writes secret values.

scripts/post_deploy_smoke.py
  One-shot Atlas/operator acceptance runner. It combines runtime doctor, strict
  health mode, WebUI machine-readable endpoints, latest-report metadata, and
  healthz into one JSON result under artifacts/deployment. It is read-only and
  does not start services, run contracts, mutate config, or send notifications.

scripts/deployment_acceptance.py
  Preferred final Atlas command. It runs runtime_readiness, optional Azure
  Student cost guard, runtime_doctor, and post_deploy_smoke in sequence, then
  writes a top-level artifacts/deployment/acceptance-*.json. If any stage fails,
  the whole acceptance result fails while still preserving every stage artifact
  for troubleshooting.
```

WebUI dashboard:

```text
Runtime Doctor panel
  Shows deployment and runtime-health status.

Ops Feed panel
  Shows recent health monitor artifacts and report notification artifacts,
  including sent/skipped_duplicate/skipped_cooldown states.
```

## 13. Dashboard Access

The WebUI must bind locally:

```text
127.0.0.1:8765
```

Access from your Mac:

```bash
ssh -i ~/.ssh/getinformation_azure_ed25519 -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
open http://127.0.0.1:8765
```

If using an existing SSH key:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
```

Optional later:

```text
Tailscale for private device access.
Cloudflare Tunnel for authenticated dashboard access.
Feishu webhook for report push and runtime health failure notifications.
Email or Telegram/Slack notification for failures.
```

Do not open the dashboard directly to the public internet in Phase 1.

## 14. Scheduling Policy

For Azure Student cost profile:

```text
15-30 min: lightweight source polling only if CPU/memory are stable
1-2 h: normal source scan
4 h: exploration loop / dynamic research agent light pass
daily: daily-heavy intelligence report
weekly: source/people/skill curator, backup verification
```

Do not run:

```text
full browser automation
local LLM inference
high-cost multi-agent loops across every item
large media enhancement jobs
```

Use high-reasoning AI APIs for selected Top clusters only.

## 15. Database Strategy

Use this order:

### Option 1: managed PostgreSQL if free/low-cost

Pros:

```text
cleaner migration
VM memory stays free
better long-term runtime truth
```

Cons:

```text
can consume credit if not free
private networking can add setup complexity
```

### Option 2: local PostgreSQL on VM

Pros:

```text
no separate Azure database bill
portable with pg_dump
simple private networking
```

Cons:

```text
uses VM RAM and disk
B1s/B2ats class may be tight
```

### Option 3: SQLite-first

Pros:

```text
cheapest and simplest
matches run capsule design
best for early student deployment
```

Cons:

```text
less ideal for multi-writer future
will eventually migrate to Postgres
```

Recommendation:

```text
If B1MS PostgreSQL free allowance is visible: use managed PostgreSQL.
If not visible: use SQLite-first or local PostgreSQL; do not pay for managed DB yet.
```

## 16. AI/API Platform Requirements

Azure VM does not include model inference for free. The system still needs external AI/search credentials.

Minimum:

```text
BRAVE_SEARCH_API_KEY
CPA_API_KEY
CPA_BASE_URL
GETINFO_CPA_MODEL
```

Optional:

```text
Google Vertex AI / Gemini credentials
GitHub token
RSSHub instance URL
Feishu webhook
Zotero/StudyOS sync paths or API config
```

Disabled unless explicitly restored:

```text
Grok/xAI
Gemini API keys that previously expired
SiliconFlow expired keys
X official API paid credits
```

Private local-only:

```text
Zhihu logged-in profile
Safari/Chrome cookies
manual browser sessions
```

## 17. Cost Guardrails

Atlas must configure:

```text
Monthly budget: USD 10
Alerts: 50%, 75%, 90%, 100%
```

Stop and ask if:

```text
Portal estimate > USD 10/month
VM selected is not free or under USD 8/month
PostgreSQL B1MS is not free and total cost exceeds cap
Public IP plus disk pushes estimate above cap
Any resource suggests Premium, HA, General Purpose, or gateway services
```

Weekly human review:

```text
Check Cost Management actual spend.
Check Storage Account size.
Check backup bundle count.
Check VM CPU/memory.
Check failed systemd timers.
Check latest artifacts/health/health-*.json.
Check artifacts/health/health-monitor-state.json for notification cooldown state.
Check latest artifacts/notifications/report-*.json.
Check artifacts/notifications/report-notifier-state.json for duplicate-delivery state.
```

## 18. Migration and Portability

The deployment must remain portable:

```text
Repo in git.
Config in YAML.
Secrets in env file outside repo.
Runtime truth in Postgres or SQLite.
Run capsules in SQLite.
Audit in JSONL.
Reports in Markdown/HTML.
Backups as tar bundles and pg_dump.
Object storage through rclone-compatible layout.
```

Restore on another VPS:

```bash
git clone <repo>
python scripts/bootstrap_runtime.py --profile vps_public
python scripts/import_runtime_bundle.py <bundle>
python scripts/restore_runtime.py <restore-dir>
python scripts/restore_acceptance.py --bundle <bundle>
python scripts/runtime_doctor.py --include-health
```

This means the system can move later:

```text
Azure -> DigitalOcean
Azure -> Google Cloud
Azure -> any Linux VPS
Azure Blob -> DigitalOcean Spaces / GCS / Backblaze / MinIO
Managed PostgreSQL -> local PostgreSQL / Neon / Supabase / Cloud SQL
```

## 19. Acceptance Checklist

Atlas should not consider setup finished until all pass:

```text
Azure budget alerts exist.
VM SSH works only from allowed IP.
WebUI is not public.
PostgreSQL is not public.
Repo is cloned under /opt/getinformation/repo.
Secrets are outside repo.
Runtime profile is vps_public.
Runtime readiness runs before systemd timers are enabled.
Runtime doctor runs.
Post-deploy smoke artifact exists under artifacts/deployment.
Systemd timers are enabled.
Backup bundle can be created.
At least one dry-run contract completes.
WebUI opens through SSH tunnel.
Reports/artifacts directory exists.
No API key appears in git status, artifacts, or logs.
```

Minimum smoke commands:

```bash
cd /opt/getinformation/repo
source .venv/bin/activate
set -a
source /opt/getinformation/secrets/env/getinformation.env
set +a

python scripts/runtime_doctor.py --include-health
python scripts/runtime_readiness.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --require-rclone \
  --require-postgres-client
python scripts/runtime_health_monitor.py --profile vps_public --repo-root /opt/getinformation/repo --include-health
python scripts/notify_latest_report.py --profile vps_public --repo-root /opt/getinformation/repo --allow-no-report
python scripts/run_contract.py --contract daily-heavy-intelligence --dry-run
python scripts/backup_runtime.py
python scripts/deployment_acceptance.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --require-rclone \
  --require-postgres-client \
  --include-secrets-inventory \
  --require-ai-secrets \
  --require-search-secrets \
  --include-cost-guard \
  --azure-region eastus2 \
  --azure-vm-sku Standard_B2ats_v2 \
  --azure-disk-gib 64 \
  --azure-blob-gib 20 \
  --azure-monthly-cap-usd 10 \
  --include-health \
  --webui-url http://127.0.0.1:8765 \
  --require-webui
systemctl list-timers 'getinfo-*'
```

## 20. Final Decision

Recommended Atlas action:

```text
Start with Plan A.
If Plan A free meters are visible, create VM + managed PostgreSQL + small storage.
If managed PostgreSQL is not free, create VM + SQLite/local Postgres only.
If total estimated cost is above USD 10/month, stop and ask.
```

This gives GetInformation a real always-on runtime while preserving the option to migrate away from Azure when credits expire.
