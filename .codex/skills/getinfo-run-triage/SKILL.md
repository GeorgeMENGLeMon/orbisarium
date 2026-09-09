---
name: getinfo-run-triage
description: Use when reviewing a failed GetInformation run trace and writing a repair proposal.
---

# GetInformation Run Triage

Read `harness/RUNBOOK.md`, the target run `summary.json`, and `trace.jsonl`.
Identify the first failing step, likely root cause, and smallest repair.
Write a proposal artifact; do not mutate production config.
