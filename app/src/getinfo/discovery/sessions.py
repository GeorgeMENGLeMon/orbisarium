"""Local execution-session compatibility, not domain identity or a scheduler."""
from __future__ import annotations

import os

from getinfo.application.permissions import digest
from getinfo.discovery.codex_policy import ContinuationRejected, runtime_config


def session_scope(jobs, *, inventory, instructions, account_scope):
    if not account_scope:
        raise PermissionError("Stable signed-in identity required for controlled session reuse")
    with jobs.research.application(read_only=True) as app:
        seed = app.journal.get("discovery_seed", "audited_export")
    return digest({"version": 1, "workspace": str(jobs.store.root.resolve()), "uid": os.getuid(),
                   "account": account_scope, "datasetClass": "grounded", "seed": seed,
                   "model": "gpt-6.1-sol", "effort": "xhigh", "policy": runtime_config(),
                   "instructions": instructions, "tools": inventory,
                   "dnsMode": os.environ.get("GETINFO_PUBLIC_DNS_MODE", "system")})


def select_session(jobs, run_id, scope_hash):
    previous_id = jobs.get(run_id)["payload"].get("previousRunId")
    if not previous_id:
        return {"threadId": None, "checkpoint": None, "fromRunId": None, "reason": "explicit_start"}
    seen = {run_id}
    while previous_id:
        if previous_id in seen or len(seen) > 12:
            raise ContinuationRejected("Continuation lineage is cyclic or exceeds the bounded scope")
        seen.add(previous_id)
        previous = jobs.get(previous_id)
        if previous["status"] in {"queued", "running"}:
            raise ContinuationRejected("Cannot resume an active investigation")
        events = jobs.events(previous_id)
        bindings = [e["value"] for e in events if e["type"] == "native_session"]
        threads = [e["value"]["threadId"] for e in events
                   if e["type"] == "runtime_event" and e["value"].get("type") == "thread"]
        if bindings and (bindings[-1].get("version") != 1 or bindings[-1].get("scopeHash") != scope_hash):
            raise ContinuationRejected("Native continuation scope changed; start a new investigation explicitly")
        if threads:
            if not bindings:
                raise ContinuationRejected("Native session is unbound; use an explicit fresh Start")
            native_id = threads[-1]
            checkpoints = [e["value"].get("checkpoint") for e in events
                           if e["type"] == "runtime_event" and e["value"].get("type") == "native_checkpoint"
                           and e["value"].get("threadId") == native_id]
            if not checkpoints or not checkpoints[-1]:
                raise ContinuationRejected("Native history has no verified checkpoint; use an explicit fresh Start")
            with jobs.research.application(read_only=True) as app:
                owners = [e["runId"] for e in app.journal.records("discovery_event")
                          if e["type"] == "runtime_event" and e["value"].get("type") == "thread"
                          and e["value"].get("threadId") == native_id]
            if owners[-1] != previous_id:
                raise ContinuationRejected("Native history already advanced; continue the latest run instead")
            return {"threadId": native_id, "checkpoint": checkpoints[-1],
                    "fromRunId": previous_id, "reason": "compatible_continuation"}
        previous_id = previous["payload"].get("previousRunId")
    raise ContinuationRejected("No bound native session in this lineage; use an explicit fresh Start")
