# Azure Student Deployment Report for GetInformation

Date: 2026-06-11
Target reader: Atlas / browser agent operating in Azure Portal
Subscription target: Azure for Students
Primary goal: run GetInformation continuously on a low-cost VPS-style Azure VM with a portable database and report/dashboard output.

## 1. Executive Decision

Use Azure Student credits as a **low-cost public runtime**, not as the only permanent home of the system.

## Atlas Execution Request

```text
Please create a low-cost Azure for Students deployment for the GetInformation system.

Use cost-first defaults:
- Region: East US 2
- Resource group: rg-getinformation-student-prod
- Runtime profile: vps_public
- Prefer free-tier eligible VM B2ats v2 or B2pts v2 if the subscription/region shows it is covered.
- If that is unavailable, ask before falling back to Standard_B1ms or Standard_B1s.
- Prefer Azure Database for PostgreSQL Flexible Server B1MS if it is covered by the 12-month free service.
- If managed PostgreSQL is not free/available, ask before choosing Docker PostgreSQL on VM or SQLite-first mode.
- Create only one VM, one storage account, one PostgreSQL server if needed, one VNet/subnet/NSG, and one public IP if direct SSH is required.
- Do not create AKS, Bastion, NAT Gateway, Load Balancer, Application Gateway, GPU VM, or public WebUI.
- NSG: allow SSH 22 only from my current public IP. Do not expose 8765 or 5432.
- WebUI must be accessed by SSH tunnel: ssh -L 8765:127.0.0.1:8765 azureuser@<vm-ip>.
- Set budget alerts at $4, $6, $8, and $10 monthly or 50/75/90/100% thresholds.
- Add tags: project=getinformation, owner=mengqingliu, env=student-prod, cost_profile=student-low-cost.
- Before creating resources, show estimated monthly cost and identify which items are covered by free service meters.

After VM creation, install Ubuntu 24.04 LTS dependencies, clone the repo under /opt/getinformation/repo, create a Python venv, run scripts/bootstrap_runtime.py --profile vps_public, prepare /opt/getinformation/secrets/env/getinformation.env without writing any API keys into git, render systemd units with scripts/install_systemd_units.py, and initialize Postgres through scripts/init_runtime_db.py if a managed database is created.
```

Recommended first deployment:

```text
Region: East US 2
Runtime profile: vps_public
VM first choice: free-tier eligible B2ats v2 or B2pts v2 if available
VM fallback: Standard_B1ms
Minimum-cost fallback: Standard_B1s
Database first choice: Azure Database for PostgreSQL Flexible Server, Burstable B1MS, 32 GB
Database fallback: Docker PostgreSQL on the VM
Backup: Azure Storage Account LRS + rclone-compatible export
WebUI: bind to 127.0.0.1 only; access via SSH tunnel
Private browser sources: disabled on Azure by default
```

The best sustainable setup is:

```text
free-tier eligible VM
+ free-tier eligible PostgreSQL B1MS
+ free/low-cost disk
+ storage account for backups
```

If the VM is **not** covered by free services, then a full 24/7 VM consumes the $100 student credit quickly. In that case:

- `Standard_B1s` may fit roughly within one year only if most storage/IP costs are free or minimal.
- `Standard_B1ms` is much more usable but usually exceeds the $100/year target.
- `Standard_B2s` is good for bursts but not student-credit sustainable.

## 2. Official Basis Checked

Microsoft states Azure for Students provides a **$100 credit valid for 12 months** without a credit card: [Azure for Students](https://azure.microsoft.com/en-us/free/students), [offer details](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p).

Microsoft’s free services page currently lists:

- Linux VM free service: **750 hours each of B2pts v2 and B2ats v2 burstable VMs for 12 months**.
- Azure Database for PostgreSQL free service: **750 hours Flexible Server Burstable B1MS, 32 GB storage, 32 GB backup for 12 months**.
- Managed Disks free service: **2 x 64 GB P6 SSD disks plus snapshot/I/O allowance for 12 months**.
- Blob Storage free service: **5 GB LRS hot block blob with read/write allowance for 12 months**.
- Cost Management is listed as free.

Reference: [Azure free services](https://azure.microsoft.com/en-us/pricing/free-services).

PostgreSQL Flexible Server has three compute tiers: Burstable, General Purpose, Memory Optimized. Pricing depends on compute, memory, and storage provisioned. Reference: [PostgreSQL compute options](https://learn.microsoft.com/en-us/azure/postgresql/compute-storage/concepts-compute).

VM and pricing source:

- [Linux VM pricing](https://azure.microsoft.com/en-us/pricing/details/virtual-machines/linux/)
- [PostgreSQL Flexible Server pricing](https://azure.microsoft.com/en-gb/pricing/details/postgresql/flexible-server/)
- Microsoft Retail Prices API queried on 2026-06-11 for `eastus2`.

## 3. Price Snapshot Used For Planning

These are not contractual. Atlas must confirm in Azure Pricing Calculator and the Portal before creating resources.

East US 2 Retail Prices API snapshot:

| Resource | Unit price | Approx month at 730 h |
| --- | ---: | ---: |
| Linux VM `Standard_B1s` | `$0.0104/hour` | `$7.59/month` |
| Linux VM `Standard_B1ms` | `$0.0208/hour` | `$15.18/month` |
| Linux VM `Standard_B2s` | `$0.0416/hour` | `$30.37/month` |
| PostgreSQL Flexible Server B1MS compute | `$0.017/hour` | `$12.41/month` |
| Standard SSD Managed Disk E6 LRS 64 GB | `$4.80/month` | `$4.80/month` |
| Standard SSD Managed Disk E10 LRS 128 GB | `$9.60/month` | `$9.60/month` |

Important:

- Free-tier eligible VM/PostgreSQL/disk may reduce these to zero while the free allowance applies.
- Public IPv4 can add a small monthly cost. Use one IP only, avoid load balancers/NAT gateways/Bastion unless explicitly needed.
- AI API cost is outside Azure VM cost unless using Azure-hosted AI services.

## 4. Sustainability Estimate

### Plan A: Student-free optimized, recommended first try

```text
VM: B2ats v2 or B2pts v2 if free allowance is available
DB: PostgreSQL Flexible Server B1MS free allowance
Disk: free P6 64 GB managed disk if available
Storage: Blob hot LRS within free 5 GB initially
Public IP: one IP, tightly controlled
```

Estimated Azure cost:

```text
$0 - $5/month before extra storage, public IPv4, and egress
```

Sustainability:

```text
Very likely sustainable under $100 for 12 months if free meters actually apply.
```

Atlas must verify in Portal:

- free service meters are attached to this student subscription
- selected region supports the free VM SKU
- quota allows VM creation

### Plan B: Credit-conservative paid fallback

```text
VM: Standard_B1s
DB: free PostgreSQL B1MS if available, otherwise SQLite first
Disk: 64 GB
```

Estimated cost:

```text
VM only: about $7.59/month
VM + 64 GB disk: about $12.39/month
VM + disk + public IP: likely around $15/month
```

Sustainability:

```text
Borderline for $100/year unless free disk/DB/IP offsets apply.
Usable for a lightweight collector, WebUI, and report pipeline, but memory is tight.
```

### Plan C: Practical stable fallback

```text
VM: Standard_B1ms
DB: free PostgreSQL B1MS or Docker PostgreSQL
Disk: 64-128 GB
```

Estimated cost:

```text
VM only: about $15.18/month
VM + 64 GB disk + public IP: roughly low-$20/month
VM + managed PostgreSQL if not free: roughly $30+/month
```

Sustainability:

```text
Good technically, not sustainable for a full year on $100 unless VM/DB free allowances apply.
Best as a 3-5 month pilot or if student credit renews/replenishes.
```

### Plan D: B2s performance mode

```text
VM: Standard_B2s
DB: PostgreSQL or Docker PostgreSQL
```

Estimated cost:

```text
VM only: about $30.37/month
With disk/IP/DB: roughly $40+/month
```

Sustainability:

```text
Not appropriate for always-on student-credit deployment.
Use only temporarily for migrations, backfills, or heavy analysis bursts.
```

## 5. Resource Configuration Atlas Should Create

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
delete_protection=manual
```

### Network

```text
VNet: vnet-getinfo-student
Address space: 10.42.0.0/16
Subnet: subnet-runtime
Subnet CIDR: 10.42.1.0/24
NSG: nsg-getinfo-runtime
```

Inbound rules:

```text
Allow SSH 22/tcp only from user's current public IP
Deny all other inbound
Do not expose 5432
Do not expose 8765
Do not expose 8000
```

WebUI access:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
open http://127.0.0.1:8765
```

Optional after setup:

```text
Install Tailscale or Cloudflare Tunnel.
Then remove broad SSH exposure and keep NSG locked.
```

Avoid:

```text
Azure Bastion
NAT Gateway
Load Balancer
Application Gateway
DDoS Protection Standard
```

These are overkill for this student runtime and can create surprise cost.

### VM

First attempt, if free service is visible:

```text
Image: Ubuntu Server 24.04 LTS
Size: B2ats v2 or B2pts v2, whichever is free-tier eligible and available
Architecture: prefer x86_64 if available; ARM is acceptable for Python-only public pipeline
Authentication: SSH key only
Username: azureuser
Public inbound ports: SSH only
```

Paid fallback:

```text
Size: Standard_B1ms
Reason: 1 vCPU / 2 GiB RAM is much safer than 1 GiB for Python + Postgres + WebUI
```

Lowest paid fallback:

```text
Size: Standard_B1s
Reason: cheapest 24/7 fallback, but memory is tight
Use managed PostgreSQL or SQLite; avoid Docker PostgreSQL if memory pressure appears
```

Disk:

```text
OS disk: 64 GB SSD, use free P6 if available
Data disk: optional 64 GB first; add 128 GB only after data grows
Disk SKU: Standard SSD LRS unless free premium P6 applies
```

VM runtime directories:

```text
/opt/getinformation/repo
/opt/getinformation/data
/opt/getinformation/artifacts
/opt/getinformation/secrets
/opt/getinformation/backups
/opt/getinformation/logs
```

### Database

First choice:

```text
Service: Azure Database for PostgreSQL Flexible Server
Tier: Burstable
Size: B1MS
Storage: 32 GB
Backup: 7 days
High availability: disabled
Zone redundant backup: disabled
Database name: getinformation
Admin user: getinfo_admin
Network: private/VNet access if Atlas can set it cleanly; otherwise firewall restrict to VM only
```

Why:

- It may be covered by the 12-month free service.
- It keeps DB memory off the VM.
- It is easier to migrate with `pg_dump`.

Fallback:

```text
Docker PostgreSQL 16 on the VM
Bind only to 127.0.0.1
Use volume under /opt/getinformation/data/postgres
Back up with pg_dump to /opt/getinformation/backups
```

Minimal fallback:

```text
SQLite capsules + JSONL artifacts only
Use Postgres later when the pipeline stabilizes
```

### Storage account

```text
Name: stgetinfo<random>
Type: StorageV2
Replication: LRS
Access tier: Hot initially
Public blob access: disabled
Containers:
  backups
  artifacts
  reports
Lifecycle:
  move old raw artifacts to Cool after 30-60 days
  optionally Archive after 180 days
```

Use:

```text
rclone sync /opt/getinformation/backups azure:getinfo-backups
rclone sync /opt/getinformation/artifacts/reports azure:getinfo-reports
```

### Monitoring and budgets

Create Cost Management budget:

```text
Monthly budget: $8
Alerts: 50%, 75%, 90%, 100%
Annual mental budget: $100 total
```

Also create:

```text
Budget alert email: user’s Microsoft/Azure email
Daily cost anomaly check
Resource tag filter: project=getinformation
```

## 6. What Atlas Needs From The User

The user should provide:

```text
1. Region preference: cost-first = East US 2
2. Current public IP for SSH allowlist
3. SSH public key
4. Confirmation that Azure student credit can be consumed
```

Commands on local Mac:

```bash
curl -4 ifconfig.me
```

If no SSH key exists:

```bash
ssh-keygen -t ed25519 -C "getinformation-azure"
cat ~/.ssh/id_ed25519.pub
```

If an existing VPS public key is already trusted and not shared publicly, it can be reused:

```bash
ls ~/.ssh/*.pub
cat ~/.ssh/<existing-key>.pub
```

Recommendation:

```text
Use a separate key for Azure if you want cleaner future rotation.
Reusing an existing public key is technically fine; never share the private key.
```

## 7. Post-Creation Setup Commands

On VM:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl ca-certificates build-essential sqlite3 postgresql-client rclone
sudo mkdir -p /opt/getinformation
sudo chown -R "$USER:$USER" /opt/getinformation
cd /opt/getinformation
git clone <YOUR_REPO_URL> repo
cd repo
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev,postgres]"
```

Bootstrap runtime:

```bash
export GETINFO_RUNTIME_PROFILE=vps_public
export GETINFO_HOME=/opt/getinformation
python3 scripts/bootstrap_runtime.py --profile vps_public --repo-root /opt/getinformation/repo
```

Create secret env:

```bash
mkdir -p /opt/getinformation/secrets/env
nano /opt/getinformation/secrets/env/getinformation.env
chmod 600 /opt/getinformation/secrets/env/getinformation.env
```

Required env skeleton:

```bash
GETINFO_RUNTIME_PROFILE="vps_public"
GETINFO_HOME="/opt/getinformation"
GETINFO_REPO="/opt/getinformation/repo"
GETINFO_ARTIFACT_ROOT="/opt/getinformation/artifacts/runs"
GETINFO_REPORT_ROOT="/opt/getinformation/artifacts/reports"
GETINFO_CACHE_ROOT="/opt/getinformation/data/cache"
GETINFO_SECRET_ROOT="/opt/getinformation/secrets"
GETINFO_BACKUP_ROOT="/opt/getinformation/backups"
GETINFO_LOG_ROOT="/opt/getinformation/logs"
GETINFO_DATABASE_URL="postgresql://getinfo:<password>@<pg-host>:5432/getinformation?sslmode=require"
GETINFO_AI_MODE="dynamic"
GETINFO_RESEARCH_AGENTS_CONFIG="/opt/getinformation/repo/config/research-agents.yaml"
BRAVE_SEARCH_API_KEY="<optional>"
GETINFO_CPA_API_KEY="<optional>"
GETINFO_CPA_BASE_URL="<optional>"
GETINFO_RCLONE_REMOTE="<optional>"
```

If Atlas created managed PostgreSQL, initialize the schema after the env file contains `GETINFO_DATABASE_URL`:

```bash
python3 scripts/init_runtime_db.py --profile vps_public --dry-run
python3 scripts/init_runtime_db.py --profile vps_public
```

If Atlas did not create managed PostgreSQL, leave `GETINFO_DATABASE_URL` empty for the first pass and rely on SQLite run capsules until a DB is approved.

Do not store:

```text
browser cookies
Zhihu login state
~/.codex/auth.json
private API keys in git
```

## 8. Systemd Services To Enable

Install units:

```bash
python3 scripts/install_systemd_units.py --profile vps_public --repo-root /opt/getinformation/repo
sudo cp /opt/getinformation/systemd-rendered/*.service /opt/getinformation/systemd-rendered/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

Start WebUI:

```bash
sudo systemctl enable --now getinfo-webui.service
```

Start low-risk timers first:

```bash
sudo systemctl enable --now getinfo-health.timer
sudo systemctl enable --now getinfo-rapid.timer
sudo systemctl enable --now getinfo-daily.timer
```

Do not enable heavy/private/browser tasks until verified:

```text
Do not enable private Zhihu/browser collectors on Azure initially.
Do not enable expensive AI-heavy schedules until API budget is configured.
```

Check:

```bash
systemctl status getinfo-webui.service
journalctl -u getinfo-daily.service -n 100 --no-pager
```

## 9. Access Pattern

WebUI is private:

```bash
ssh -L 8765:127.0.0.1:8765 azureuser@<vm-public-ip>
```

Then open:

```text
http://127.0.0.1:8765
```

Reports live in:

```text
/opt/getinformation/artifacts/reports
```

Runs live in:

```text
/opt/getinformation/artifacts/runs
```

Backups live in:

```text
/opt/getinformation/backups
```

## 10. What Not To Do

Do not create:

```text
GPU VM
AKS
Azure Bastion
Application Gateway
NAT Gateway
Premium SSD larger than needed
Public PostgreSQL open to 0.0.0.0/0
Public WebUI
Large Log Analytics workspace retention
```

Do not run on Azure initially:

```text
macOS Safari collector
foreground browser automation
logged-in Zhihu private scraping
high-volume screenshot collection
large full-text mirror crawling
```

Those remain local/hybrid until explicitly approved.

## 11. Final Recommendation

Ask Atlas to create **Plan A** first:

```text
East US 2
free-tier eligible VM if available
PostgreSQL Flexible Server B1MS free tier if available
64 GB disk
Storage Account LRS
single SSH-restricted public IP
WebUI via SSH tunnel
monthly budget $8
```

If the free-tier VM SKU is unavailable:

```text
Use Standard_B1ms for stability if you accept a 3-5 month pilot.
Use Standard_B1s if the goal is stretching $100 toward one year and analysis workload is light.
```

The database should preferably be managed PostgreSQL B1MS if free allowance is visible. If not, start with SQLite/Postgres-on-VM only until the system proves value.
