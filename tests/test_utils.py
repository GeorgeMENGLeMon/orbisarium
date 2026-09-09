from __future__ import annotations

import re
import sys
from types import SimpleNamespace

from getinfo.utils import load_data, run_dir, write_json


def test_load_data_parses_json_without_invoking_yaml(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text('{"value": 7}', encoding="utf-8")
    calls: list[str] = []

    def fake_safe_load(text: str) -> dict[str, object]:
        calls.append(text)
        return {"wrong_parser": True}

    monkeypatch.setitem(sys.modules, "yaml", SimpleNamespace(safe_load=fake_safe_load))

    assert load_data(config_path) == {"value": 7}
    assert calls == []


def test_load_data_falls_back_to_yaml_for_non_json_mapping(tmp_path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("value: 7\nitems:\n  - one\n", encoding="utf-8")

    assert load_data(config_path) == {"value": 7, "items": ["one"]}


def test_write_json_replaces_unwritable_existing_file_when_parent_is_writable(tmp_path) -> None:
    output = tmp_path / "summary.json"
    output.write_text('{"stale": true}\n', encoding="utf-8")
    output.chmod(0o444)

    write_json(output, {"status": "pass"})

    assert load_data(output) == {"status": "pass"}


def test_run_dir_reuses_canonical_existing_run_across_utc_day_boundaries(tmp_path) -> None:
    run_id = "golden_run_20260717T235900Z_deadbeef"
    canonical = tmp_path / "2026-07-17" / run_id
    accidental_retry = tmp_path / "2026-07-18" / run_id
    canonical.mkdir(parents=True)
    accidental_retry.mkdir(parents=True)
    (canonical / "agent-worker-results").mkdir()

    assert run_dir(run_id, tmp_path) == canonical


def test_run_dir_uses_current_utc_partition_for_a_new_run(tmp_path) -> None:
    path = run_dir("new_unique_run", tmp_path)

    assert path.parent.parent == tmp_path
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.parent.name)
    assert path.name == "new_unique_run"
