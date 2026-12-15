# Azure Deployment Checklist

Date: 2026-05-26

## Goal

Deploy the always-on public-source part of GetInformation on Azure under an Azure for Students
subscription, while keeping the first-year cost inside the `USD 100` annual student credit when
possible.

Private browser-authenticated sources such as personal Zhihu feeds should stay on the Mac first.

## First Recommendation

The best starting shape is:

1. one small Linux VM on Azure
2. one 64 GiB OS disk; no managed data disk by default
3. SQLite first, or local Postgres only if needed
4. no managed database on day one
5. no paid public IP unless you really need it
6. Tailscale or tunnel-based access for admin/UI
7. object storage only for lightweight artifact backup

This is the configuration most likely to fit comfortably inside the student budget.

## Region Choice

Use a low-cost US region unless you have a strong reason to optimize for Asia latency.

### Recommended default

- `East US`

Reasons:

- consistently low VM price
- broad availability
- good compatibility for small VM types

### Acceptable alternatives

- `West US 3`
- `Central US`

### Use only if latency matters more than price

- `Southeast Asia`
- `Japan East`

Reason:

- they are noticeably more expensive for the same burstable VM sizes

## Region Price Snapshot

Official Azure Retail Prices API snapshot on `2026-05-26`, Linux on-demand:

| Region | `B1ls` | `B1s` | `B2s` |
| --- | ---: | ---: | ---: |
| `eastus` | `0.0052/hr` | `0.0104/hr` | `0.0416/hr` |
| `westus3` | `0.0052/hr` | `0.0104/hr` | `0.0416/hr` |
| `centralus` | `0.00624/hr` | `0.0125/hr` | `0.0499/hr` |
| `southeastasia` | `0.0066/hr` | `0.0132/hr` | `0.0528/hr` |
| `japaneast` | `0.0068/hr` | `0.0136/hr` | `0.0544/hr` |

Conclusion:

- `East US` and `West US 3` are the cheapest among the sample set.
- `Southeast Asia` and `Japan East` are noticeably more expensive.

## Azure Student Benefits To Use

Check these in the Azure portal before building, because student offers can change by date and
eligibility.

Expected useful benefits:

- `USD 100` credit over 12 months
- `750 hours/month` of burstable VM free amount for `B1s`, `B2pts v2`, and `B2ats v2`
- `750 hours/month` of Azure Database for PostgreSQL Flexible Server `B1MS`
- `32 GB` PostgreSQL storage
- `32 GB` PostgreSQL backup storage
- first `100 GB/month` outbound internet bandwidth free

Important caution:

- do not assume every "12 months free" item resets every year just because the student subscription
  itself can renew
- treat the portal’s current free-service inventory as the source of truth

## Machine Configuration

### Option A: best first deployment

- Region: `East US`
- VM size: `Standard_B1s`
- OS: `Ubuntu 24.04 LTS`
- Disk: `Standard SSD E4 (32 GB)` or `E6 (64 GB)`
- DB: `SQLite`
- Access: `Tailscale` or tunnel, no public IP

Use this for:

- `rapid_scan`
- `source_discovery`
- `daily`
- X/official/blog/paper/forum/developer-event collection
- report generation

Why:

- most likely to stay inside the student budget
- enough for Python + SQLite + Codex CLI calls
- simplest migration path later

### Option B: same VM, but local Postgres

- Region: `East US`
- VM size: `Standard_B1s`
- OS: `Ubuntu 24.04 LTS`
- Disk: `Standard SSD E6 (64 GB)` recommended
- DB: local Docker Postgres or local system Postgres
- Access: still avoid public IP if possible

Use this only if:

- you need stronger SQL querying
- you want to align earlier with the long-term Postgres architecture

Risk:

- memory is tighter on `B1s`
- browser automation on the same VM becomes less comfortable

### Option C: managed Postgres

- VM: `Standard_B1s`
- DB: Azure Database for PostgreSQL Flexible Server `B1MS`

Use this only if:

- your portal confirms the free PostgreSQL benefit is active
- you want the DB to survive VM rebuilds cleanly

Reason not to start here:

- more moving parts
- not needed for the first public-source deployment

## Disk Choice

From Azure Retail Prices API on `2026-05-26`:

- `E4 LRS (32 GB)` = `USD 2.40/month`
- `E6 LRS (64 GB)` = `USD 4.80/month`
- `E10 LRS (128 GB)` = `USD 9.60/month`

Recommendation:

- Start with `E4` if using SQLite and aggressive artifact cleanup.
- Start with `E6` if you expect local Postgres, more logs, or more screenshots.
- Avoid `E10` unless you know you need it.

## Network Choice

Standard public IPv4 static IP in the sampled regions:

- `USD 0.005/hour`
- about `USD 3.65/month`
- about `USD 43.80/year`

This is a large cost on a `USD 100/year` budget.

Recommendation:

- do not attach a paid public IP at first
- use one of:
  - `Tailscale`
  - `Cloudflare Tunnel` for HTTP dashboards
  - Azure serial console / portal access for emergency recovery

Only add a public IP if:

- you have a clear remote access need that the tunnel/private network cannot satisfy

## Database Decision

### Phase 1

- use `SQLite`
- keep DB file on the VM disk
- back up DB and JSONL artifacts to object storage

### Phase 2

- if SQL/reporting pressure grows, move to local Postgres on the same VM

### Phase 3

- only then consider Azure PostgreSQL Flexible Server

This keeps cost and operational complexity low while the collectors are still evolving.

## API Platform Plan

Do not put everything on Azure just because the VM is on Azure.

### Use now

- `Codex ChatGPT account auth` for Codex runtime tasks already supported by the repo
- `Brave Search API` if you keep the current low-cost plan
- `Zhihu OpenAPI` for search/hotlist quotas if you keep the current key

### Keep external, not Azure-hosted

- OpenAI API, if you later enable it
- Brave
- Zhihu
- any future X-related provider

Reason:

- these services are already external APIs
- Azure adds no cost advantage here by itself

### Do not start with

- Azure OpenAI for this project’s first deployment

Reason:

- approval/access complexity
- separate usage billing
- not necessary while `codex exec` is already covering the model side

## Cost Models

### Model 1: lean and likely safe

- free `B1s` VM hours
- `E4` disk
- no public IP
- `10-20 GB` lightweight blob backup

Estimated cost:

- VM: `USD 0`
- Disk: `USD 28.8/year`
- Blob: around `USD 2.5-5/year`
- Total: about `USD 31-35/year`

### Model 2: lean with public IP

- free `B1s` VM hours
- `E4` disk
- one Standard public IP
- light blob backup

Estimated cost:

- VM: `USD 0`
- Disk: `USD 28.8/year`
- Public IP: `USD 43.8/year`
- Blob: around `USD 2.5-5/year`
- Total: about `USD 75-80/year`

### Model 3: paid compute, no free VM benefit assumed

- paid `B1s`
- `E4` disk
- public IP

Estimated cost:

- VM: about `USD 91/year`
- Disk: about `USD 29/year`
- Public IP: about `USD 44/year`
- Blob: about `USD 3-5/year`
- Total: about `USD 167-169/year`

This does not fit the student credit budget.

## Monthly Rate Reminders

Set Azure Cost Management budget alerts immediately.

### Recommended alert thresholds

- `USD 10/month` warning
- `USD 15/month` stronger warning
- `USD 20/month` action threshold

### Watch these first

- public IP
- VM running time if free VM benefit is not actually being applied
- managed database if accidentally created
- snapshots and Blob growth if screenshots are kept too aggressively

## Deployment Checklist

### Portal and subscription

- Confirm the subscription is `Azure for Students`
- Confirm the remaining credit
- Confirm current free monthly service entitlements in the portal
- Enable cost alerts and budget notifications

### Resource group and region

- Create one resource group for `getinformation`
- Choose `East US` unless latency or policy requires another region

### Compute

- Create `Ubuntu 24.04 LTS`
- Choose `Standard_B1s`
- Attach `E4` or `E6` Standard SSD
- Disable unnecessary monitoring add-ons at first

### Network

- Prefer no public IP
- Use private/admin access via Tailscale or tunnel
- If public IP is unavoidable, document the extra annual cost immediately

### Runtime

- Install Python env
- Install repo
- Install `systemd` timers
- Configure `rclone`
- Store env files under `/opt/getinformation/secrets/env/`
- Keep `~/.codex/auth.json` outside normal backups

### Storage and backup

- Keep SQLite and JSONL on the VM disk
- Back up DB + reports + selected artifacts to Azure Blob or another object store
- Exclude browser profiles and auth files from ordinary backups

### Source policy

- Run public collectors 24/7 on Azure
- Keep personal Zhihu browser-authenticated collection on Mac first
- Sync those private-source outputs into the central knowledge layer later if needed

## What Not To Deploy On Day One

- no browser-heavy always-on Zhihu collector on Azure
- no heavy screenshot retention policy
- no managed DB unless you already need it
- no `B2s` unless you knowingly accept higher burn
- no Azure OpenAI unless you specifically need it

## Bottom Line

If you use:

- `East US`
- `B1s`
- free VM entitlement
- `E4` or `E6`
- no paid public IP
- SQLite first

then Azure for Students is a very good fit, and the annual `USD 100` credit should be enough with
comfortable margin.

If you add:

- paid public IP
- paid compute with no free entitlement
- managed DB
- browser-heavy automation

then the budget can go from comfortable to tight very quickly.
