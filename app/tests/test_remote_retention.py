from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.remote_retention import build_remote_execution_program
from getinfo.runtime.retention import RetentionItem


def _item(root: Path, path: Path, action_id: str) -> RetentionItem:
    import hashlib

    return RetentionItem(
        id=action_id,
        path=path.relative_to(root).as_posix(),
        retention_class="ephemeral",
        action="delete_after_approval",
        size_bytes=path.stat().st_size,
        mtime_ns=path.stat().st_mtime_ns,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        reason="test",
    )


def test_remote_program_preflights_all_targets_before_unlink(tmp_path: Path) -> None:
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    items = (_item(tmp_path, first, "first"), _item(tmp_path, second, "second"))
    second.write_bytes(b"changed")

    completed = subprocess.run(
        [sys.executable, "-"],
        input=build_remote_execution_program(tmp_path, items),
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 2
    assert json.loads(completed.stdout)["status"] == "blocked_preflight"
    assert first.exists()


def test_remote_program_unlinks_only_validated_targets(tmp_path: Path) -> None:
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    items = (_item(tmp_path, first, "first"), _item(tmp_path, second, "second"))

    completed = subprocess.run(
        [sys.executable, "-"],
        input=build_remote_execution_program(tmp_path, items),
        text=True,
        capture_output=True,
        check=False,
    )

    result = json.loads(completed.stdout)
    assert completed.returncode == 0, result
    assert result["status"] == "pass"
    assert result["executedActionIds"] == ["first", "second"]
    assert not first.exists()
    assert not second.exists()
