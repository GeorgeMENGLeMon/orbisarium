from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from getinfo.source_documents.page_avail import insert_notice, iter_targets


def _load_module():
    script = Path(__file__).resolve().parents[1] / "scripts" / "page_avail.py"
    spec = importlib.util.spec_from_file_location("page_avail", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_insert_notice_after_frontmatter() -> None:
    source = "---\ntitle: Test\n---\n\n# Heading\n\nBody\n"

    updated, changed = insert_notice(source, statement="这是我拥有版权或已获授权的文本。", label="page_avail")

    assert changed is True
    assert updated.startswith("---\ntitle: Test\n---\n\n> [page_avail] 这是我拥有版权或已获授权的文本。")
    assert "# Heading" in updated


def test_insert_notice_is_idempotent() -> None:
    source = "> [page_avail] 这是我拥有版权或已获授权的文本。\n\nHello\n"

    updated, changed = insert_notice(source, statement="这是我拥有版权或已获授权的文本。", label="page_avail")

    assert changed is False
    assert updated == source


def test_iter_targets_defaults_to_original_source_raw_markdown(tmp_path: Path) -> None:
    files = {
        "original.md",
        "source-note.md",
        "raw_snapshot.markdown",
        "content.md",
        "reading-companion.analysis.zh.md",
        "notes.txt",
    }
    for name in files:
        (tmp_path / name).write_text("x", encoding="utf-8")

    targets = sorted(path.name for path in iter_targets(tmp_path))

    assert targets == ["content.md", "original.md", "raw_snapshot.markdown", "source-note.md"]


def test_script_module_still_runs() -> None:
    module = _load_module()

    assert callable(module.main)
