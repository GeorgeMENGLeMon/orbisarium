"""Host-owned process supervision; executable/config are never tool arguments."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

from filelock import FileLock

from getinfo.discovery.investigations import Investigations


def _terminate(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        process.wait(timeout=2)
        return
    except PermissionError:
        # Darwin can return EPERM while an owned group is exiting. This is not
        # proof of absence: keep the bounded group check and final kill below.
        pass
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        time.sleep(0.02)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=2)


class InvestigationRunner:
    def __init__(self, store, *, worker_python=None, worker_command=None, timeout=1200):
        if not 0 < timeout <= 1200:
            raise ValueError("Deadline must be positive and no more than 1200 seconds")
        self.store, self.timeout = store, timeout
        self.worker_python = worker_python
        self.worker_command = worker_command

    def __call__(self, job, stop=None):
        jobs = Investigations(self.store)
        run_id = job["id"]
        current = jobs.get(run_id)
        if current["status"] not in {"queued", "running"} or jobs.cancelled(run_id):
            return "interrupted", [{"error": "Investigation cancelled or already stopped"}]
        with FileLock(str(self.store.root / "discovery-runner.lock"), timeout=0):
            self.store.update_job(run_id, "running", [])
            root = self.store.root / "artifacts/discovery" / run_id
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            command = self.worker_command
            if command is None:
                if not self.worker_python or not Path(self.worker_python).is_file():
                    raise ValueError("Configured isolated Codex worker Python required")
                command = (str(self.worker_python), "-m", "getinfo.discovery.worker", "--root", str(self.store.root), "--run-id", run_id)
            env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
                   "GETINFO_DISCOVERY_SUPERVISED": "1", "OPENAI_API_KEY": "", "CODEX_API_KEY": ""}
            started = time.monotonic()
            interrupted = False
            with (root / "worker.private.log").open("ab") as log:
                process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=log, start_new_session=True)
                try:
                    while process.poll() is None:
                        if jobs.cancelled(run_id) or (stop and stop.is_set()) or time.monotonic()-started >= self.timeout:
                            interrupted = True
                            _terminate(process)
                            break
                        time.sleep(0.1)
                finally:
                    _terminate(process)
            state = jobs.result(run_id)
            completions = [e["value"] for e in state["events"] if e["type"] == "completion"]
            status = "interrupted" if interrupted else "success" if process.returncode == 0 and completions else "partial" if state["draft"] else "failed"
            results = [{"name": "Research investigation", "runId": run_id,
                        "analysisId": state["draft"]["id"] if state["draft"] else None,
                        "outcome": "draft_ready" if state["draft"] else "no_completed_draft"}]
            results += [{"id": m["eventId"], "name": "Captured source", "outcome": m.get("outcome", "captured")} for m in state["materials"] if m["runId"] == run_id]
            if status != "success":
                results[0]["error"] = "Investigation interrupted; saved materials retained" if interrupted else "No verified complete model answer; inspect task details"
                if not interrupted and any(e["type"] == "worker_error" and
                        e["value"].get("code") == "native_continuation_rejected" for e in state["events"]):
                    results[0]["error"] = "Native continuation rejected. Start a fresh investigation; previous results remain saved."
            self.store.update_job(run_id, status, results)
            jobs.event(run_id, "host_finished", {"status": status, "exitCode": process.returncode,
                       "elapsedSeconds": round(time.monotonic()-started, 3)})
            return status, results
