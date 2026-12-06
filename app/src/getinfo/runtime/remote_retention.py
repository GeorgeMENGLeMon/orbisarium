from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, Iterable

from getinfo.runtime import recovery_manifest
from getinfo.runtime.retention import RetentionItem


def build_remote_execution_program(
    runtime_root: Path,
    items: Iterable[RetentionItem],
) -> str:
    payload = {
        "runtimeRoot": str(Path(runtime_root)),
        "items": [
            {
                "id": item.id,
                "path": item.path,
                "sizeBytes": item.size_bytes,
                "sha256": item.sha256,
                "action": item.action,
            }
            for item in items
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f'''import hashlib
import json
import os
import stat
import sys

payload = json.loads({encoded!r})
root = os.path.realpath(payload["runtimeRoot"])
validated = []
try:
    if not os.path.isabs(root) or not os.path.isdir(root):
        raise RuntimeError("runtime root is not an absolute directory")
    for item in payload["items"]:
        rel = item["path"]
        if item.get("action") != "delete_after_approval":
            raise RuntimeError("non-delete action reached remote executor")
        if os.path.isabs(rel) or ".." in rel.split("/"):
            raise RuntimeError("unsafe relative path")
        target = os.path.abspath(os.path.join(root, rel))
        if os.path.commonpath([root, target]) != root:
            raise RuntimeError("target escapes runtime root")
        metadata = os.lstat(target)
        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeError("target is not a regular file")
        if metadata.st_size != int(item["sizeBytes"]):
            raise RuntimeError("target size changed")
        digest = hashlib.sha256()
        with open(target, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        if not item.get("sha256") or digest.hexdigest() != item["sha256"]:
            raise RuntimeError("target hash changed")
        validated.append((item, target, metadata.st_dev, metadata.st_ino))
except (OSError, RuntimeError) as exc:
    print(json.dumps({{"status": "blocked_preflight", "errorType": exc.__class__.__name__, "reason": str(exc)}}))
    raise SystemExit(2)

executed = []
reclaimed = 0
for item, target, expected_dev, expected_ino in validated:
    current = os.lstat(target)
    if current.st_dev != expected_dev or current.st_ino != expected_ino:
        print(json.dumps({{"status": "blocked_race", "executedActionIds": executed}}))
        raise SystemExit(3)
    os.unlink(target)
    executed.append(item["id"])
    reclaimed += int(item["sizeBytes"])
print(json.dumps({{"status": "pass", "executedActionIds": executed, "reclaimedBytes": reclaimed}}))
'''


def execute_remote_retention(
    remote: str,
    runtime_root: Path,
    items: Iterable[RetentionItem],
    *,
    timeout: int | None = None,
) -> dict[str, Any]:
    program = build_remote_execution_program(runtime_root, items)
    completed = subprocess.run(
        ["ssh", remote, "python3 -"],
        input=program,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Remote retention returned invalid JSON: {completed.stderr[-500:]}") from exc
    if completed.returncode != 0 or payload.get("status") != "pass":
        raise RuntimeError(f"Remote retention failed: {payload}")
    return payload


def collect_remote_recovery_manifest(
    remote: str,
    runtime_root: Path,
    *,
    timeout: int | None = None,
) -> dict[str, Any]:
    root = str(Path(runtime_root))
    module_source = Path(recovery_manifest.__file__).read_text(encoding="utf-8")
    trailer = '''
if __name__ == "__main__":
    import sys
    root = Path(sys.argv[1])
    payload = redact_manifest_for_output(build_recovery_manifest(root, root))
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
'''
    completed = subprocess.run(
        ["ssh", remote, f"python3 - {shlex.quote(root)}"],
        input=module_source + trailer,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"Remote manifest scan failed: {completed.stderr[-1000:]}")
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Remote manifest scan returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Remote manifest scan returned a non-object payload")
    return payload
