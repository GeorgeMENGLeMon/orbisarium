from __future__ import annotations

import hashlib
import json
import datetime as dt
import os
from pathlib import Path
import tempfile
from contextlib import contextmanager
from typing import Iterator

from filelock import FileLock

from getinfo.harness.capabilities import ModelRequest, ModelResponse, ProviderHealth
from getinfo.harness.provider_errors import is_transient_provider_error
from getinfo.utils import utc_now


_NON_PROVIDER_HEALTH_ERRORS = frozenset({"invalid_structured_output"})
_HEALTH_RECEIPTS_PER_BINDING = 20


def _retain_health_receipts_per_binding(
    receipts: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Bound history without letting a hot route evict every other route."""

    indexes_by_binding: dict[tuple[str, str, str], list[int]] = {}
    for index, item in enumerate(receipts):
        key = (
            str(item.get("provider") or ""),
            str(item.get("model") or ""),
            str(item.get("binding") or ""),
        )
        indexes_by_binding.setdefault(key, []).append(index)
    retained_indexes = {
        index
        for indexes in indexes_by_binding.values()
        for index in indexes[-_HEALTH_RECEIPTS_PER_BINDING:]
    }
    return [
        item for index, item in enumerate(receipts) if index in retained_indexes
    ]


def provider_binding_hash(payload: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class SafeModelTraceWriter:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def record(self, *, request: ModelRequest, response: ModelResponse) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "event": "model_driver.completed"
            if response.status == "completed"
            else "model_driver.not_completed",
            "request_id": request.request_id,
            "agent_id": request.agent_id,
            "provider": response.provider,
            "model": response.model,
            "status": response.status,
            "error_type": response.error_type,
            "fallback_used": response.fallback_used,
            "prompt_sha256": hashlib.sha256(
                request.prompt.encode("utf-8")
            ).hexdigest(),
            "prompt_chars": len(request.prompt),
            "schema_sha256": hashlib.sha256(
                json.dumps(
                    request.output_schema,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest(),
            "at": utc_now(),
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
            handle.write("\n")


class ProviderHealthReceiptStore:
    """Persist content-free live provider receipts for strict routing."""

    def __init__(
        self,
        path: str | Path,
        *,
        ttl_seconds: int = 86_400,
        transient_failure_threshold: int = 3,
    ) -> None:
        self.path = Path(path)
        self.ttl_seconds = ttl_seconds
        self.transient_failure_threshold = max(1, transient_failure_threshold)

    @contextmanager
    def _locked(self, *, exclusive: bool) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        lock = FileLock(str(lock_path))
        with lock:
            lock_path.chmod(0o600)
            yield

    def _load_unlocked(self) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        receipts = payload.get("receipts", []) if isinstance(payload, dict) else []
        return [item for item in receipts if isinstance(item, dict)]

    def record(self, response: ModelResponse, *, binding: str) -> None:
        # A task-specific schema miss is handled by the agent quality loop. It
        # proves that the provider responded, so it must not trip the shared
        # transport-health circuit for unrelated workers using the same model.
        if response.error_type in _NON_PROVIDER_HEALTH_ERRORS:
            return
        verified = response.metadata.get("verified_capabilities", [])
        if response.status == "completed" and not verified:
            verified = ["structured_output"]
        verified_capabilities = sorted(
            {str(item) for item in verified if str(item).strip()}
        )
        with self._locked(exclusive=True):
            try:
                owner = self.path.stat()
            except FileNotFoundError:
                owner = self.path.parent.stat()
            receipts = self._load_unlocked()
            receipts.append(
                {
                    "provider": response.provider,
                    "model": response.model,
                    "binding": binding,
                    "status": response.status,
                    "error_type": response.error_type,
                    "verified_capabilities": verified_capabilities,
                    "at": utc_now(),
                }
            )
            payload = {
                "schemaVersion": 1,
                "receipts": _retain_health_receipts_per_binding(receipts),
            }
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
                temp_path = Path(handle.name)
            try:
                os.chown(temp_path, owner.st_uid, owner.st_gid)
            except PermissionError:
                # Non-privileged writers already own their temporary file. A
                # privileged operator must preserve the runtime service owner.
                pass
            temp_path.chmod(0o600)
            os.replace(temp_path, self.path)
            self.path.chmod(0o600)

    def lookup(
        self,
        provider: str,
        model: str,
        *,
        binding: str,
    ) -> ProviderHealth | None:
        with self._locked(exclusive=False):
            receipts = self._load_unlocked()
        matching = [
            item
            for item in receipts
            if item.get("provider") == provider
            and item.get("model") == model
            and item.get("binding") == binding
        ]
        if not matching:
            return None
        now = dt.datetime.now(dt.UTC)
        fresh: list[dict[str, object]] = []
        for item in matching:
            try:
                checked = dt.datetime.fromisoformat(str(item["at"]))
            except (KeyError, ValueError):
                continue
            if (now - checked).total_seconds() <= self.ttl_seconds:
                fresh.append(item)
        if not fresh:
            return None
        latest = fresh[-1]
        recent = fresh[-20:]
        successes = sum(item.get("status") == "completed" for item in recent)
        consecutive_failures = 0
        for item in reversed(recent):
            if item.get("status") == "completed":
                break
            consecutive_failures += 1
        last_error_type = (
            str(latest.get("error_type") or "live_smoke_failed")
            if latest.get("status") != "completed"
            else None
        )
        transient_failure_tolerated = (
            latest.get("status") != "completed"
            and is_transient_provider_error(last_error_type)
            and successes > 0
            and consecutive_failures < self.transient_failure_threshold
        )
        verified_capabilities = sorted(
            {
                str(capability)
                for item in recent
                if item.get("status") == "completed"
                for capability in item.get("verified_capabilities", [])
                if str(capability).strip()
            }
        )
        status = (
            "available"
            if latest.get("status") == "completed" or transient_failure_tolerated
            else "degraded"
        )
        return ProviderHealth(
            provider=provider,
            model=model,
            status=status,
            checked_at=str(latest["at"]),
            error_type=None if status == "available" else last_error_type,
            recent_success_rate=successes / len(recent),
            details={
                "receipt_count": len(fresh),
                "source": "live_smoke_receipt",
                "verified_capabilities": verified_capabilities,
                "consecutive_failures": consecutive_failures,
                "last_error_type": last_error_type,
                "transient_failure_tolerated": transient_failure_tolerated,
            },
        )
