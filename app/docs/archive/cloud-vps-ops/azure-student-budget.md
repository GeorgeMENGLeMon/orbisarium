# Azure Student Budget

Date: 2026-05-26

## Summary

For this project, Azure can work well as the always-on runtime host.

The short answer:

- Yes, an Azure student subscription is enough for a small first-year deployment.
- If you use the included free VM hours and keep the machine modest, `USD 100/year` is enough.
- If you pay normal on-demand prices for the whole stack, `USD 100/year` is usually not enough once
  you add disk, public IP, and some storage.

The biggest hidden cost is not the VM itself. It is often:

- public IP
- managed disk
- optional managed database
- extra browser automation headroom

## Official References

- Azure for Students:
  - `USD 100` credit usable within 12 months.
  - annual renewal while you remain eligible as a student.
  - 12-month free monthly amounts for some services are listed as `new Azure customers only`.
- Azure for Students free services include:
  - `750 hours` of `B1s`, `B2pts v2`, and `B2ats v2` burstable VMs.
  - `750 hours` of Azure Database for PostgreSQL Flexible Server `B1MS`, plus `32 GB` storage and `32 GB` backup storage.
- Azure bandwidth pricing:
  - first `100 GB/month` of internet egress is free.

## Current Price Inputs Used

These numbers were pulled from Azure official pricing sources on `2026-05-26`.

East US Linux VM compute from Azure Retail Prices API:

- `Standard_B1ls`: `USD 0.0052/hour`
- `Standard_B1s`: `USD 0.0104/hour`
- `Standard_B2s`: `USD 0.0416/hour`

Managed disk from Azure Retail Prices API, East US:

- Standard SSD `E4 LRS`: `USD 2.40/month`
- Standard SSD `E6 LRS`: `USD 7.20/month`

Public IP from Azure Retail Prices API, East US:

- Standard IPv4 Static Public IP: `USD 0.005/hour`
  - about `USD 3.65/month`
  - about `USD 43.80/year`

Blob storage hot LRS:

- around `USD 0.0208/GB/month`

## Simple Annual Math

Assume `730 hours/month`.

### VM compute only

- `B1ls`: `0.0052 * 730 = USD 3.80/month` -> about `USD 45.55/year`
- `B1s`: `0.0104 * 730 = USD 7.59/month` -> about `USD 91.10/year`
- `B2s`: `0.0416 * 730 = USD 30.37/month` -> about `USD 364.42/year`

### Add a small disk

- `B1s + E4`: about `USD 9.99/month` -> about `USD 119.90/year`
- `B1s + E6`: about `USD 14.79/month` -> about `USD 177.10/year`

### Add a public IP

- `B1s + E4 + Standard Public IP`:
  - about `USD 13.64/month`
  - about `USD 163.70/year`

### Add small blob backup/archive

If you keep `20 GB` of artifacts in Blob hot LRS:

- `20 * 0.0208 = USD 0.416/month`
- about `USD 5/year`

## What This Means In Practice

### Case 1: Best first-year Azure student setup

Use:

- free `B1s` VM hours from Azure for Students
- local SQLite on the VM
- small `E4` OS disk
- no public IP if possible
- small blob archive only

Estimated cost:

- compute: `USD 0` within free monthly amount
- disk: about `USD 2.40/month`
- blob archive: about `USD 0.4-1/month`
- total: about `USD 35-45/year`

This fits comfortably under `USD 100/year`.

### Case 2: First-year Azure student setup with public IP

Use:

- free `B1s` VM hours
- `E4` disk
- one Standard public IP

Estimated cost:

- compute: `USD 0`
- disk: about `USD 28.8/year`
- public IP: about `USD 43.8/year`
- small blob archive: about `USD 5/year`
- total: about `USD 78-85/year`

This still fits under `USD 100/year`, but there is much less headroom.

### Case 3: Same setup without relying on free VM hours

Use:

- paid `B1s`
- `E4` disk
- Standard public IP

Estimated cost:

- VM: about `USD 91/year`
- disk: about `USD 29/year`
- public IP: about `USD 44/year`
- blob archive: about `USD 5/year`
- total: about `USD 165-170/year`

This does not fit under `USD 100/year`.

## Database Choice

For this project, the database decision matters a lot.

### Cheapest

Run:

- SQLite for runtime and run capsules
- optional JSONL artifacts

Cost impact:

- almost zero beyond VM disk

This is enough for the first deployment.

### Better but still affordable in year one

Use:

- local Postgres inside the same VM

Cost impact:

- no separate Azure database charge
- only more RAM pressure on the VM

This is the best cost/performance choice for a tiny always-on deployment.

### Managed PostgreSQL

Azure for Students lists a PostgreSQL Flexible Server free amount:

- `750 hours` of `B1MS`
- `32 GB` storage
- `32 GB` backup storage

That can be attractive in year one. But there are two cautions:

1. it is a 12-month free amount and should be treated as a first-year benefit unless your portal
   clearly shows otherwise
2. it adds service complexity before the project really needs it

My recommendation is still:

- start with SQLite or local Postgres on the VM
- move to managed Postgres only when concurrency, reporting, or migration pressure makes it worth it

## Memory Reality

The VM size decision is not just about cost.

### `B1ls`

- very cheap
- only `0.5 GB` memory class
- too tight for comfortable Python + Postgres + browser work

Not recommended except for a minimal scheduler with almost no local services.

### `B1s`

- much more realistic for a first deployment
- enough for:
  - systemd
  - Python collectors
  - SQLite
  - light local Postgres if tuned carefully
  - occasional Codex CLI calls

Not enough for comfortable always-on browser automation.

### `B2s`

- much healthier technically
- too expensive to fit a `USD 100/year` budget if charged normally

This becomes viable only if:

- free student quota covers it, or
- you are willing to spend beyond the annual credit

## Public IP Warning

There is one important Azure-specific wrinkle:

- Basic SKU public IPs are retired or being retired, so do not plan around old Basic IP behavior.
- Standard public IP pricing is materially noticeable on a tiny budget.

If you can avoid a public IP, you save a lot.

Possible approaches:

- Tailscale / private overlay network
- Cloudflare Tunnel for HTTP dashboards
- Azure-native console and outbound-only workflows when possible

For a first deployment, avoiding a paid public IP can be the difference between:

- comfortably inside budget
- or barely fitting

## Recommendation

For your situation, the most sensible first Azure deployment is:

1. one small Linux VM
2. use the free `B1s` hours if your student subscription exposes them
3. keep storage tiny: `E4` or `E6`
4. run SQLite first, or local Postgres only if needed
5. avoid managed DB at the start
6. avoid a paid public IP if you can
7. keep private-source browser collection on your Mac first, not on Azure

That gives you:

- 24/7 public-source collection on Azure
- low annual cost
- room to spend credit on experiments instead of infrastructure overhead

## Bottom Line

If you use Azure student free VM hours plus a small disk, then yes, `USD 100` is enough for a
year, and likely with comfortable margin.

If you run a fully paid VM with public IP all year, `USD 100` is usually not enough.

So the right framing is:

- Azure student credit is enough for a lean first-year deployment
- it is not enough for a relaxed, overprovisioned deployment with paid networking and heavier VM sizes
