from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from filelock import FileLock

from getinfo.utils import new_run_id, utc_now


_RETRYABLE_STATUSES = {
    "running",
    "failed",
    "failed_preflight",
    "blocked_quality_gate",
}


class ContractCheckpointStore:
    """Keep one stable run id across supervised contract restarts."""

    def __init__(
        self,
        path: str | Path,
        *,
        contract_id: str,
        resume_key: str,
        max_attempts: int,
        run_id_factory: Callable[[], str] | None = None,
    ) -> None:
        self.path = Path(path)
        self.contract_id = str(contract_id)
        self.resume_key = str(resume_key)
        self.max_attempts = max(1, int(max_attempts))
        self.run_id_factory = run_id_factory or (lambda: new_run_id(self.contract_id))
        self.lock = FileLock(str(self.path.with_suffix(self.path.suffix + ".lock")))

    def _load_unlocked(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write_unlocked(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self.path.parent,
            prefix=self.path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            temporary = Path(handle.name)
        temporary.chmod(0o600)
        os.replace(temporary, self.path)
        self.path.chmod(0o600)

    def begin(self, *, explicit_run_id: str | None = None) -> dict[str, Any]:
        with self.lock:
            current = self._load_unlocked()
            current_status = str(current.get("status") or "")
            current_attempt = int(current.get("attempt") or 0)
            same_contract = (
                current.get("contract_id") == self.contract_id
                and current.get("resume_key") == self.resume_key
            )
            can_resume = (
                same_contract
                and current_status in _RETRYABLE_STATUSES
                and current_attempt < self.max_attempts
            )
            exhausted_interruption = (
                same_contract
                and current_status in _RETRYABLE_STATUSES
                and current_attempt >= self.max_attempts
            )
            if exhausted_interruption and explicit_run_id is None:
                payload = {
                    **current,
                    "status": "resume_exhausted",
                    "last_result_status": current_status,
                    "should_run": False,
                    "updated_at": utc_now(),
                }
                self._write_unlocked(payload)
                return payload
            if explicit_run_id:
                run_id = str(explicit_run_id)
                can_resume = same_contract and current.get("run_id") == run_id
            elif can_resume:
                run_id = str(current["run_id"])
            else:
                run_id = self.run_id_factory()
            attempt = current_attempt + 1 if can_resume else 1
            payload = {
                "schema_version": 1,
                "contract_id": self.contract_id,
                "resume_key": self.resume_key,
                "run_id": run_id,
                "status": "running",
                "attempt": attempt,
                "max_attempts": self.max_attempts,
                "resumed_from_status": current_status if can_resume else None,
                "should_run": True,
                "started_at": current.get("started_at") if can_resume else utc_now(),
                "attempt_started_at": utc_now(),
                "updated_at": utc_now(),
            }
            self._write_unlocked(payload)
            return payload

    def finish(self, result: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            current = self._load_unlocked()
            run_id = str(result.get("run_id") or "")
            if not current or str(current.get("run_id") or "") != run_id:
                raise ValueError("contract checkpoint run id mismatch")
            result_status = str(result.get("status") or "failed")
            attempt = int(current.get("attempt") or 0)
            status = result_status
            if result_status in _RETRYABLE_STATUSES and attempt >= self.max_attempts:
                status = "resume_exhausted"
            payload = {
                **current,
                "status": status,
                "last_result_status": result_status,
                "should_run": False,
                "artifact_dir": result.get("artifact_dir"),
                "trace_path": result.get("trace_path"),
                "finished_at": utc_now(),
                "updated_at": utc_now(),
            }
            self._write_unlocked(payload)
            return payload

    @staticmethod
    def exit_code(checkpoint: dict[str, Any]) -> int:
        status = str(checkpoint.get("status") or "failed")
        if status in {"passed", "skipped"}:
            return 0
        if status == "resume_exhausted" or status.startswith("blocked"):
            return 75
        return 1
