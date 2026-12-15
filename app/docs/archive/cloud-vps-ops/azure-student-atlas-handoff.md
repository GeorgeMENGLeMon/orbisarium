# Azure Student Deployment Handoff for GetInformation

Date: 2026-06-11
Target executor: Atlas / ChatGPT Agent Mode / Azure Portal browser agent
Subscription target: Azure for Students
System target: GetInformation public runtime + database + WebUI + scheduled reports + backups

Latest complete Atlas deployment report:

- [azure-student-atlas-deployment-report-2026-06-12.md](/Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/operations/azure-student-atlas-deployment-report-2026-06-12.md)

## 0. Executive Decision

Use Azure Student as a low-cost, always-on public runtime for GetInformation.

Recommended first deployment:

```text
Azure for Students
-> East US 2
-> Free-service eligible Linux VM if available
-> Free-service eligible PostgreSQL Flexible Server B1MS if available
-> small LRS storage account for backups/artifacts
-> WebUI bound to 127.0.0.1 and accessed through SSH tunnel or Tailscale
```

Do not move private logged-in collectors to Azure in the first version.

```text
Mac local runtime:
  Zhihu / browser-login / private profile / private screenshots

Azure VPS runtime:
  official sources / papers / X fallback / GitHub / HN / RSS / finance / WebUI / reports
```

This is the safest split: Azure stays portable and cheap; private browser state stays local and does not leak into server backups.

## 1. Official Student Benefits to Verify

Atlas must verify the following in Azure Portal before creating resources.

Official Azure pages currently state:

- Azure for Students includes **$100 credit for 12 months**, no credit card required.
- Azure free services currently include selected VM hours, PostgreSQL Flexible Server B1MS hours, storage, and other small allowances, subject to subscription/region availability.
- Cost Management Budgets can be created with monthly reset and alerts.

Official references:

- [Azure for Students](https://azure.microsoft.com/en-us/free/students)
- [Azure for Students offer details](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p)
- [Azure free services](https://azure.microsoft.com/en-us/pricing/free-services)
- [Azure Pricing Calculator](https://azure.microsoft.com/en-us/pricing/calculator/)
- [Azure Cost Management budgets](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/tutorial-acm-create-budgets)
- [Azure Public IP pricing](https://azure.microsoft.com/en-us/pricing/details/ip-addresses/)
- [Azure Database for PostgreSQL pricing](https://azure.microsoft.com/en-us/pricing/details/postgresql/flexible-server/)

Important: the Portal estimate is authoritative for the exact subscription, region, and SKU. If the Portal estimate disagrees with this document, stop and ask before creating paid resources.

## 2. Sustainability Judgment

### Best case: free VM + free PostgreSQL meter applies

Expected monthly cost:

```text
$0-$8/month
```

Likely paid items:

```text
Public IPv4
small storage over free allowance
disk/storage operations
egress if reports/media grow
```

Verdict:

```text
Sustainable for 12 months under $100 if artifacts/media are kept lean.
```

### Medium case: free VM, but database/disk/IP charged

Expected monthly cost:

```text
$10-$20/month
```

Verdict:

```text
Good for a several-month pilot.
Not guaranteed to last a full year unless usage is trimmed or credits are renewed.
```

### Risk case: VM and managed database both charged normally

Expected monthly cost:

```text
$25-$45/month
```

Verdict:

```text
Not sustainable for a full year on $100.
Use only for a short pilot, or switch to cheaper VPS / local SQLite / self-hosted Postgres.
```

### Hard stop rule

Atlas must stop and ask before creation if:

```text
The selected VM is not free-service eligible.
The selected PostgreSQL B1MS server is not free-service eligible.
Portal estimate is above $10/month.
Any required resource asks for General Purpose, Premium, HA, GPU, Bastion, NAT Gateway, or AKS.
```

## 3. Azure Region Choice

Default:

```text
East US 2
```

Why:

- Usually cheaper and broadly available.
- Good enough for collectors, reports, WebUI through SSH tunnel.
- Latency is less important than cost because the system is mostly background processing.

Alternative if East US 2 does not expose the free SKUs:

```text
West US 3
Central US
South Central US
Japan East
Southeast Asia
```

Decision rule:

```text
Pick the cheapest region where the free-service eligible VM and PostgreSQL SKU are both available.
Prefer cost over latency.
```

## 4. Resource Group

Create:

```text
Resource group: rg-getinformation-student-prod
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

## 5. Compute: VM Configuration

### Plan A: preferred

```text
Name: vm-getinfo-student-01
Image: Ubuntu Server 24.04 LTS
Size first choice: Standard_B2ats_v2
Architecture: x86_64
Auth: SSH public key only
Username: azureuser
OS disk: 64 GiB Standard SSD LRS
Auto-shutdown: disabled if always-on collection is required
```

Why `Standard_B2ats_v2` first:

- It is listed in Azure free-service families when eligible.
- x86_64 is safer for Python wheels and browser/headless tooling than Arm.
- It is enough for the first GetInformation runtime if we avoid heavy local model inference.

### Plan B: if `B2ats_v2` unavailable

```text
Standard_B2pts_v2
```

Use only if Atlas confirms Arm64 compatibility is acceptable. Python should mostly work, but some binary wheels and browser tooling can be more annoying.

### Plan C: paid fallback, ask first

```text
Standard_B1ms
```

Use for:

- Python collectors
- WebUI
- PostgreSQL client
- light local database

Do not choose it without asking if it is charged normally.

### Avoid for first deployment

```text
Standard_B2s always-on
Any GPU VM
Any D-series / E-series paid VM
Windows VM
Spot VM for the always-on runtime
```

Spot is cheap but can be evicted, so it is not the main scheduler/runtime.

## 6. Database Configuration

### Preferred: managed PostgreSQL Flexible Server

```text
Service: Azure Database for PostgreSQL Flexible Server
Name: pg-getinfo-student-01
Tier: Burstable
SKU: B1MS
Storage: 32 GiB
Backup retention: 7 days
High availability: off
Public network access: off if private VNet integration is straightforward
Database name: getinformation
Admin user: getinfo_admin
```

Why managed PostgreSQL:

- Keeps VM memory free for collectors and WebUI.
- Easier backup/restore than a VM-only database.
- Better migration path to Azure/GCP/DigitalOcean/any VPS.
- Matches GetInformation design:

```text
Postgres = long-term runtime truth
SQLite = run capsule / local replay
JSONL = audit trail
Markdown/HTML = human-readable output
Object storage = migration archive
```

### Network rule

Best:

```text
Private access inside VNet only.
```

Acceptable first version:

```text
Public access limited to VM outbound IP only.
```

Do not:

```text
Expose PostgreSQL 5432 to the internet.
Use General Purpose tier.
Enable HA.
Enable read replicas.
```

### Fallback if managed PostgreSQL is not free

Option 1:

```text
Run PostgreSQL 16 in Docker on the VM.
Bind to 127.0.0.1 only.
Back up with pg_dump to Azure Storage.
```

Option 2:

```text
SQLite-first pilot.
Use Postgres later when cost is confirmed.
```

Atlas should ask before choosing the fallback.

## 7. Storage and Backup Configuration

Create one Storage Account:

```text
Name: stgetinfostudent<random>
Region: same as resource group
Performance: Standard
Redundancy: LRS
Access tier: Hot
Public access: disabled
```

Containers:

```text
backups
artifacts
reports
```

Use it for:

```text
pg_dump backups
SQLite run capsules
JSONL traces
report outputs
selected media assets
```

Initial retention policy:

```text
Raw artifacts: keep 30 days hot
Reports: keep indefinitely unless size grows
SQLite capsules: keep 90 days
Postgres dumps: daily for 7 days, weekly for 8 weeks
Private local artifacts: do not upload by default
```

Initial size cap:

```text
5 GiB total artifacts target
Alert manually if approaching 10 GiB
```

Do not store on Azure:

```text
browser profiles
cookies
~/.codex/auth.json
Zhihu logged-in session
private screenshots unless explicitly approved
large video/audio dumps
```

## 8. Network and Security

Create:

```text
VNet: vnet-getinfo-student
Address space: 10.42.0.0/16
Subnet: subnet-runtime
Subnet CIDR: 10.42.1.0/24
NSG: nsg-getinfo-runtime
```

Inbound rules:

```text
Allow TCP 22 from user's current public IP only.
Deny all other inbound.
```

Do not expose:

```text
5432 PostgreSQL
8765 WebUI
8000 app/backend
9090 metrics
```

WebUI access should use SSH tunnel:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
open http://127.0.0.1:8765
```

Optional later:

```text
Tailscale
Cloudflare Tunnel
WireGuard
```

If using Tailscale later, keep WebUI bound to private network / localhost. Do not make it public.

## 9. Cost Controls

Immediately create budgets:

```text
Budget A: $5/month
Budget B: $8/month
Budget C: $10/month
```

Alerts:

```text
50%
75%
90%
100%
```

Scope:

```text
rg-getinformation-student-prod if possible
subscription scope if RG budget is unavailable
```

Budget email:

```text
Use the Azure account email.
```

Important:

- Budgets are alerts, not hard spending caps.
- Azure cost/usage data can lag.
- Check Cost Analysis daily for the first week.

## 10. Price Snapshot for Planning

Planning numbers pulled from Azure Retail Prices API for East US 2 on 2026-06-11. These are not a quote.

```text
Standard_B2ats_v2 Linux: about $0.0094/hour -> about $6.86/month if not free
Standard_B2pts_v2 Linux: about $0.0084/hour -> about $6.13/month if not free
Standard_B1ms Linux:     about $0.0208/hour -> about $15.18/month
Standard_B2s Linux:      about $0.0416/hour -> about $30.37/month

PostgreSQL B1MS:         about $0.017/hour  -> about $12.41/month if not free

64 GiB Standard SSD E6:  about $4.80/month
128 GiB Standard SSD E10: about $9.60/month
Public IPv4: official IP pricing page lists around $0.004/hour class pricing, roughly low single-digit dollars/month
```

Monthly estimate examples:

```text
Best case:
  VM free + PostgreSQL free + small storage/IP charged
  about $3-$8/month

Practical paid fallback:
  B1ms paid + self-hosted Postgres + 64 GiB disk + public IP
  about $22-$28/month

Bad first deployment:
  B2s paid + managed PostgreSQL paid + 128 GiB disk + public IP
  about $55+/month
```

The system is sustainable on Azure Student for one year only in the best/free-meter case.

## 11. What Runs on Azure

Run these on Azure:

```text
official AI source collectors
paper collectors: arXiv / OpenAlex / Semantic Scholar style sources
GitHub release/watchlist collectors
HN / RSS / developer events / YouTube RSS
X low-cost fallback chain where allowed
market and finance public collectors
candidate queue
signal scoring
research expansion
dynamic research agents via external API keys
report generation
WebUI dashboard
systemd timers
database migrations
backups and restore scripts
```

Do not run initially:

```text
Zhihu logged-in browser collector
Safari/Chrome profile scraping
desktop GUI automation
private browser screenshots
large local LLM inference
heavy image/video generation loops
```

## 12. What Must Be Uploaded to the VM

Atlas should prepare this server layout:

```text
/opt/getinformation/
  repo/
  data/
    postgres/
    runs/
    cache/
  artifacts/
    runs/
    reports/
    media/
  secrets/
    env/
    rclone/
    vertex/
  backups/
```

Upload/clone:

```text
GetInformation/getinformation-codex repo
config/*.yaml
contracts/*.yaml
systemd/*.service and *.timer
scripts/*.py and *.sh
docs/operations/*
```

Do not upload:

```text
local browser profiles
private cookies
~/.codex/auth.json
raw private Zhihu captures
temporary local screenshots unless explicitly selected
```

Private local capsules can later be synced as sanitized artifacts.

## 13. Required Secrets

Create:

```text
/opt/getinformation/secrets/env/getinformation.env
```

Permissions:

```bash
sudo mkdir -p /opt/getinformation/secrets/env
sudo chown -R azureuser:azureuser /opt/getinformation/secrets
chmod 700 /opt/getinformation/secrets
touch /opt/getinformation/secrets/env/getinformation.env
chmod 600 /opt/getinformation/secrets/env/getinformation.env
```

Expected environment variables:

```bash
GETINFO_RUNTIME_PROFILE=vps_public
GETINFO_RUNTIME_STATE_DB=/opt/getinformation/data/runtime.sqlite
GETINFO_DATABASE_URL=postgresql://getinfo_admin:<password>@<postgres-host>:5432/getinformation
GETINFO_WEBUI_HOST=127.0.0.1
GETINFO_WEBUI_PORT=8765

CPA_API_KEY=
CPA_BASE_URL=
GETINFO_CPA_MODEL=
GETINFO_CPA_API_STYLE=auto

BRAVE_SEARCH_API_KEY=

GOOGLE_APPLICATION_CREDENTIALS=/opt/getinformation/secrets/vertex/vertex-service-account.json
VERTEX_PROJECT_ID=
VERTEX_LOCATION=

RCLONE_CONFIG=/opt/getinformation/secrets/rclone/rclone.conf
```

Secret rules:

```text
Never commit secrets.
Never write API keys to systemd unit files directly.
Never upload ~/.codex/auth.json to object storage.
Never sync browser profiles or cookies.
Keep private-source credentials out of vps_public.
```

## 14. SSH Public Key and IP Commands

Run on the Mac:

```bash
curl -4 ifconfig.me
```

This returns the current public IPv4 for the NSG allowlist.

Check existing SSH keys:

```bash
ls -la ~/.ssh/*.pub
cat ~/.ssh/id_ed25519.pub
```

If no key exists, create a new Azure-specific key:

```bash
ssh-keygen -t ed25519 -C "getinformation-azure-student" -f ~/.ssh/getinfo_azure_ed25519
cat ~/.ssh/getinfo_azure_ed25519.pub
```

Can an existing DigitalOcean VPS public key be reused?

```text
Yes, if the matching private key is still on your Mac and you trust its exposure history.
Better: create a new Azure-specific key so access can be rotated independently.
```

If using the new key:

```bash
ssh -i ~/.ssh/getinfo_azure_ed25519 azureuser@<vm-public-ip>
```

## 15. VM Bootstrap Commands

After VM creation:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip python3-dev build-essential \
  curl unzip jq sqlite3 postgresql-client rclone tmux

sudo mkdir -p /opt/getinformation/{repo,data,artifacts,secrets,backups}
sudo chown -R azureuser:azureuser /opt/getinformation
```

Clone repo:

```bash
cd /opt/getinformation
git clone <YOUR_REPO_URL> repo
cd repo
```

Install Python environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e ".[dev]"
```

Initialize runtime:

```bash
source /opt/getinformation/secrets/env/getinformation.env
python scripts/init_runtime_db.py --profile vps_public
```

Install services:

```bash
python scripts/install_systemd_units.py --profile vps_public --repo-root /opt/getinformation/repo
sudo cp /opt/getinformation/systemd-rendered/*.service /opt/getinformation/systemd-rendered/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now getinfo-webui.service
sudo systemctl enable --now getinfo-health.timer
sudo systemctl enable --now getinfo-rapid.timer
sudo systemctl enable --now getinfo-daily-heavy.timer
sudo systemctl enable --now getinfo-exploration.timer
sudo systemctl enable --now getinfo-experiments.timer
sudo systemctl enable --now getinfo-backup.timer
sudo systemctl enable --now getinfo-report-push.timer
sudo systemctl enable --now getinfo-weekly.timer
```

If unit/script names differ, inspect:

```bash
ls systemd scripts
python scripts/install_systemd_units.py --help
```

## 16. Systemd Runtime Expectations

Use systemd for the always-on runtime:

```text
getinfo-webui.service
getinfo-rapid.timer
getinfo-x.timer
getinfo-discovery.timer
getinfo-daily-heavy.timer
getinfo-exploration.timer
getinfo-experiments.timer
getinfo-backup.timer
getinfo-report-push.timer
getinfo-health.timer
getinfo-weekly.timer
```

Use tmux only for:

```text
manual debugging
interactive long-running backfill
watching logs
one-off repair sessions
```

Do not rely on tmux as the production scheduler.

## 17. Validation Checklist

Atlas should run:

```bash
cd /opt/getinformation/repo
source .venv/bin/activate
pytest
python scripts/runtime_doctor.py --profile vps_public --repo-root /opt/getinformation/repo
python scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml --dry-run
python scripts/backup_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
python scripts/notify_latest_report.py --profile vps_public --repo-root /opt/getinformation/repo --allow-no-report
python scripts/runtime_doctor.py --profile vps_public --repo-root /opt/getinformation/repo --include-health
systemctl status getinfo-webui.service
systemctl list-timers | grep getinfo
```

For Azure/VPS production report push, configure `FEISHU_WEBHOOK_URL` in the
server-side secret env file. For local Mac-only testing, the same notifier can
use Notification Center with `GETINFO_REPORT_NOTIFY_CHANNEL=macos`.

After WebUI is reachable on the VPS itself, run the strict production acceptance
gate. This is stronger than local smoke tests because it must execute on a real
Linux systemd host with the `vps_public` profile:

```bash
python scripts/vps_acceptance.py \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --include-secrets-inventory \
  --require-ai-secrets \
  --require-search-secrets \
  --include-cost-guard \
  --webui-url http://127.0.0.1:8765 \
  --require-webui
```

Expected artifacts:

```text
/opt/getinformation/artifacts/deployment/vps-acceptance-<timestamp>.json
/opt/getinformation/artifacts/deployment/webui-remote-acceptance-<timestamp>.json
```

To send only those final proof files back to the local development machine,
download `/opt/getinformation/artifacts/deployment/` or a runtime bundle, then
run locally:

```bash
cd /Users/mengqingliu/Project/GetInformation/getinformation-codex
python3 scripts/import_acceptance_artifacts.py /path/to/downloaded/deployment \
  --profile local_dev \
  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex
python3 scripts/goal_loop_status.py
```

The importer copies only validated `vps_public` pass artifacts and writes an
`acceptance-import-<timestamp>.json` receipt. It rejects failing artifacts and
unsafe tar paths, so it is safe to use for proof回流 without restoring all
runtime state.

Preferred local one-command deploy + proof回流 after Atlas creates the VM and
SSH access works:

```bash
cd /Users/mengqingliu/Project/GetInformation/getinformation-codex
python3 scripts/remote_vps_deploy.py \
  --host azureuser@<vm-public-ip> \
  --ssh-key ~/.ssh/getinfo_azure_ed25519 \
  --bundle backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz \
  --repo-url <YOUR_REPO_URL> \
  --local-profile local_dev \
  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex
python3 scripts/goal_loop_status.py
```

This uploads the selected portable runtime bundle, prepares `/opt/getinformation`
on the real Azure Linux VM, verifies the bundle with restore acceptance, runs
strict VPS/WebUI acceptance, fetches the exact acceptance JSON files returned by
that run, imports them locally, and then refreshes the goal scoreboard. It does
not copy secrets, browser profiles, Codex auth, or the full runtime database.

The goal-loop production gate expects the local
`artifacts/deployment/remote-vps-acceptance-<timestamp>.json` receipt from this
command, plus imported `vps-acceptance-*.json` and
`webui-remote-acceptance-*.json` artifacts. Do not satisfy final production proof
by hand-writing or manually copying only the imported acceptance JSON files.
The remote runner receipt must include preflight status, remote command status,
imported artifact count, and the exact remote artifact sources fetched from the
VPS.

The top-level `remote-vps-deploy-<timestamp>.json` receipt is useful for
operator review because it links the bootstrap and acceptance phases. It is not
accepted by itself as production proof unless the nested remote acceptance
receipt is `status=pass` and the imported VPS/WebUI artifacts exist.

The remote runner performs a preflight before strict acceptance. It checks that
the remote repo exists, `scripts/vps_acceptance.py` is callable,
`scripts/webui_remote_acceptance.py` is callable, and
`/opt/getinformation/artifacts/deployment` is writable. If preflight fails, it
stops before the full acceptance run and writes a local
`remote-vps-acceptance-<timestamp>.json` receipt that the WebUI Deployment
Monitor can display. Do not use `--skip-preflight` for final production proof.
If the remote repo or scripts are missing, the failed receipt includes
`remediation.kind=remote_bootstrap_required` plus bootstrap command templates.
It also includes `localBootstrapCommand`, which points at
`scripts/remote_vps_bootstrap.py` to upload a runtime bundle and prepare the
target runtime from the local Mac.
Use those commands to repair the VPS, then rerun `remote_vps_deploy.py` or
`remote_vps_acceptance.py`; the failed remediation receipt itself is not
production proof.

From local Mac:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
open http://127.0.0.1:8765
```

Acceptance:

```text
WebUI opens through SSH tunnel.
Postgres connection works.
Dry-run contract writes artifacts.
SQLite capsule is created.
JSONL traces are created.
Daily/report output is discoverable.
Runtime doctor and health mode pass.
WebUI `/api/goal-loop` returns goal-loop progress and the Dashboard shows a Goal Loop panel.
WebUI `/api/intelligence-monitor` returns agent trace and graph-change summaries, and the Dashboard shows Agent Traces and Graph Changes panels.
WebUI `/api/source-monitor` returns source coverage, source health, failed sources, and failed collector/contract steps.
WebUI `/api/deployment-monitor` returns readiness, post-deploy, cost guard, secrets inventory, VPS acceptance, remote WebUI acceptance status, deployment/WebUI production gate gaps, and safe remediation command templates for missing production gates.
Restore acceptance artifact has status pass and `restoreMode=portable_runtime_bundle`.
Report push artifact has `notification.status=sent`, and `artifacts/notifications/report-notifier-state.json` exists after sending the latest report pointer through Feishu on VPS or macOS Notification Center on local Mac.
Remote VPS acceptance receipt has status pass, preflight.status pass, remote.status pass, and import.importedCount >= 2.
VPS acceptance artifact has status pass and profile vps_public.
WebUI remote acceptance artifact has status pass and profile vps_public.
Systemd timers are active.
No private collectors run on vps_public.
Budget alerts exist.
No public inbound port except SSH from current IP.
```

## 18. Backup and Migration Requirements

Daily backup:

```bash
cd /opt/getinformation/repo
source .venv/bin/activate
python scripts/backup_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
sudo systemctl enable --now getinfo-backup.timer
```

The backup runner writes portable bundles under:

```text
/opt/getinformation/backups/runtime-bundles/
```

If `GETINFO_RCLONE_REMOTE` is configured, it copies bundles to:

```text
<GETINFO_RCLONE_REMOTE>/runtime-bundles
```

Migration target should be able to restore from:

```text
repo git remote
portable runtime bundle
optional Postgres dump inside the bundle
SQLite runtime state inside the bundle
artifacts/reports, JSONL traces, SQLite capsules, config YAML
secrets recreated manually
```

Restore on a new Azure/VPS target:

```bash
cd /opt/getinformation/repo
source .venv/bin/activate
export GETINFO_RUNTIME_PROFILE=vps_public
export GETINFO_HOME=/opt/getinformation
export GETINFO_RUNTIME_STATE_DB=/opt/getinformation/data/runtime.sqlite
python scripts/restore_runtime.py /tmp/getinformation-runtime-<timestamp>.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

Verify the same bundle safely for the production migration gate without
mutating the live runtime:

```bash
python scripts/restore_acceptance.py \
  --bundle /tmp/getinformation-runtime-<timestamp>.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo
```

If the bundle contains a Postgres dump and the target env has a valid
`GETINFO_DATABASE_URL`, restore it explicitly:

```bash
python scripts/restore_runtime.py /tmp/getinformation-runtime-<timestamp>.tar.gz \
  --profile vps_public \
  --repo-root /opt/getinformation/repo \
  --restore-postgres
```

After restore, re-add API keys and provider secrets manually in:

```text
/opt/getinformation/secrets/env/getinformation.env
```

The system should not depend on Azure-specific services except:

```text
VM
Postgres endpoint
object storage target
systemd on Linux
```

That means it can migrate later to:

```text
DigitalOcean VPS
Google Cloud Compute Engine
Azure new VM
any Linux VPS
managed Postgres
self-hosted Postgres
```

## 19. Student Benefits to Use

Use:

```text
Azure for Students $100 credit
Azure free-service meters
Cost Management budgets
Education Hub / Azure Dev Tools for Teaching if available
GitHub Student Developer Pack for adjacent services
Microsoft Learn / free training resources
```

Possible useful GitHub Student Pack services outside Azure:

```text
domain/DNS trials
monitoring trials
developer tools
additional small hosting credits
JetBrains student license
```

Do not burn Azure credit on:

```text
Azure OpenAI before routing is stable
AKS
Bastion
NAT Gateway
Azure Firewall
Application Gateway
GPU VM
Premium disks
large managed databases
always-on browser automation
```

## 20. Atlas Creation Prompt

Give Atlas this prompt:

```text
Create a cost-first Azure for Students deployment for GetInformation.

Use subscription: Azure for Students.
Use region: East US 2 unless the free-service SKUs are unavailable there.

Create:
- Resource group: rg-getinformation-student-prod
- Tags:
  project=getinformation
  owner=mengqingliu
  env=student-prod
  cost_profile=student-low-cost
  runtime=vps_public
- Ubuntu Server 24.04 LTS VM
- VM first choice: Standard_B2ats_v2, but only if the Portal shows it is free-service eligible or estimated cost is acceptable
- VM second choice: Standard_B2pts_v2, only if Arm64 compatibility is acceptable
- VM fallback: Standard_B1ms only after asking for confirmation
- SSH public key auth only
- NSG: allow TCP 22 only from my current public IP
- Do not expose WebUI, PostgreSQL, app backend, or metrics publicly
- PostgreSQL first choice: Azure Database for PostgreSQL Flexible Server, Burstable B1MS, 32 GiB storage, 7-day backup, no HA
- PostgreSQL fallback: local Docker PostgreSQL on VM, only after asking
- Storage Account: Standard LRS, Hot, public access disabled
- Containers: backups, artifacts, reports
- Budgets: $5, $8, $10 monthly with 50%, 75%, 90%, 100% alerts

Before creating anything:
1. Show the Azure Portal estimated monthly cost.
2. State exactly which resources are covered by Azure free-service meters in this subscription and region.
3. Stop and ask me if estimated recurring cost is above $10/month.
4. Stop and ask me before creating any paid non-free core resource.

Do not create:
- AKS
- Azure Bastion
- NAT Gateway
- Load Balancer
- Application Gateway
- GPU VM
- Azure Firewall
- Azure OpenAI
- Premium disk
- HA database
- public WebUI

After creation:
- Install Ubuntu packages for Python, git, sqlite3, postgresql-client, rclone, tmux.
- Create /opt/getinformation layout.
- Clone the GetInformation repo.
- Create Python venv and install the repo.
- Create /opt/getinformation/secrets/env/getinformation.env with permissions 600.
- Set GETINFO_RUNTIME_STATE_DB=/opt/getinformation/data/runtime.sqlite.
- Initialize database.
- Install systemd units for WebUI, rapid scan, daily-heavy, exploration backlog, experiment workbench, backup, report push, weekly curator, and runtime health monitor.
- Validate WebUI through SSH tunnel only.
```

## 21. Information the User Must Provide to Atlas

Atlas needs:

```text
1. Region preference: cost-first, default East US 2.
2. Current public IPv4.
3. SSH public key.
4. Confirmation that it may create resources that consume Azure Student credit.
```

Commands:

```bash
curl -4 ifconfig.me
cat ~/.ssh/id_ed25519.pub
```

If no SSH key:

```bash
ssh-keygen -t ed25519 -C "getinformation-azure-student" -f ~/.ssh/getinfo_azure_ed25519
cat ~/.ssh/getinfo_azure_ed25519.pub
```

## 22. Final Recommendation

Start with Plan A only:

```text
free-service eligible B2ats_v2 VM
free-service eligible PostgreSQL Flexible Server B1MS
small LRS storage account
SSH tunnel WebUI
strict budgets
no private browser collectors
```

If free-service eligibility is not available, do not force Azure. Either:

```text
run a short Azure pilot under $10/month, or
use the existing DigitalOcean VPS, or
run local Mac + periodic cloud sync until the pipeline is stable.
```

The goal is not to build a big Azure stack. The goal is a portable, inspectable, low-cost research intelligence runtime.
## Remote Acceptance Suite

After the Azure VM exists, use the suite entrypoint below as the preferred proof command. It runs the remote deploy path, imports returned VPS/WebUI/source coverage artifacts, and writes one local suite receipt. This command is proof-oriented: `--validate-only` is useful before deployment, but it does not count as production proof.

```bash
python3 scripts/remote_acceptance_suite.py \
  --host azureuser@<vm-public-ip> \
  --ssh-key /Users/mengqingliu/.ssh/getinfo_azure_ed25519 \
  --bundle backups/runtime-bundles/getinformation-runtime-20260613T071500Z.tar.gz \
  --repo-url <YOUR_REPO_URL> \
  --local-profile local_dev \
  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex
```

Expected proof artifacts after a real remote run:

- `artifacts/deployment/remote-vps-acceptance-*.json`
- `artifacts/deployment/vps-acceptance-*.json`
- `artifacts/deployment/webui-remote-acceptance-*.json`
- `artifacts/deployment/deployment-proof-verification-*.json`
- `artifacts/deployment/remote-acceptance-suite-*.json`

Before the VM is ready, validate local inputs only:

```bash
python3 scripts/remote_acceptance_suite.py \
  --host azureuser@<vm-public-ip> \
  --ssh-key /Users/mengqingliu/.ssh/getinfo_azure_ed25519 \
  --bundle backups/runtime-bundles/getinformation-runtime-20260613T071500Z.tar.gz \
  --repo-url <YOUR_REPO_URL> \
  --local-profile local_dev \
  --repo-root /Users/mengqingliu/Project/GetInformation/getinformation-codex \
  --validate-only
```
