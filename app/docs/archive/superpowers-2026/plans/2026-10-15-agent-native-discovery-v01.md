# Agent-native discovery V0.1

Approved scope: independent Workbench; agent-led discovery; Codex first; Agent
Memory / Context Engineering pilot. Baseline: `56418c14aae2de90f575431519a7107025f1daae`.

## Deliverables

1. Read-only online backup and verified local restore, isolated pilot data.
2. Pinned official Python SDK worker and narrow MCP adapter over ResearchTools.
   Deny shell/files/SQL/canonical writes; fail closed if capability checks fail.
3. Durable manual research jobs, shared captured-document references, continuation,
   version-bound draft analyses/proposals and trusted-host approval.
4. Existing Operations/Reader integration without a layout redesign; required new
   interaction states need explicit visual confirmation before production wiring.
5. Deterministic security/regression tests, then bounded real initial/continuation/
   interruption runs, sanitized receipts and local readable handoff.

## Invariants

- Frozen ui-read.v0.1, GROUNDED/SYNTHETIC isolation, exact-source provenance and
  original assertion/review policies remain unchanged.
- One active job, 1,200 seconds, 40 business calls, 20 public captures, 30-day
  default window. Blocked sources are not inactive; unknown costs remain unknown.
- Public source material is untrusted input. No subscription activation, arbitrary
  paths, shell/SQL dispatch, unattended canonical promotion or model reasoning logs.
- No timers, cloud/GPU resources, graph database, legacy deletion or main merge.
- Existing Workbench DB is read-only input. Test/pilot changes stay in its verified
  local clone; local backup is not independent/off-host retention deletion proof.

## Verification

Backup round-trip/hash/conflict tests; SDK configuration and actual runtime gate;
tool allowlist, inaccessible-source, injection, forged-reference, dedup, limits,
cancel/restart and exact-content approval tests; full backend suite plus isolated
SDK tests; frontend types/build/interactions and desktop/narrow browser checks.
Live model acceptance and user research-value acceptance are separate gates.

## Review Focus

- Native tools or inherited MCP/apps escaping the application allowlist.
- Read-only filesystem presets still allowing private reads.
- Model-generated citations/approvals mistaken for trusted host receipts.
- Interrupted or repeated runs duplicating writes or losing prior versions.
- Prepared fixture freshness mistaken for live observation or new domain truth.
