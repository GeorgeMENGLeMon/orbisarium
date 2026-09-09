from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.reporting.source_reading import (
    apply_source_reading_translations,
    render_source_reading_markdown,
    source_reading_manifest,
)


ROOT = Path(__file__).resolve().parents[1]


def _source_dossier() -> dict[str, object]:
    return {
        "evidence_quotes": {
            "quotes": [
                {
                    "quote": "The artifact keeps the original source sentence unchanged.",
                    "thread_role": "main_post",
                    "translation_zh": "",
                    "context_zh": "",
                    "language_notes_zh": "",
                    "locator": "X 主帖第 1 段",
                    "canonical_source_url": "https://x.com/example/status/1",
                    "evidence_id": "segment_1",
                }
            ]
        },
        "source_reading_policy": {
            "privacy_scope": "public",
            "source_complete": True,
            "expected_segment_count": 1,
        },
    }


def test_translation_merge_never_changes_verified_source_text() -> None:
    dossier = _source_dossier()

    merged, diagnostics = apply_source_reading_translations(
        dossier,
        {
            "translations": [
                {
                    "evidence_id": "segment_1",
                    "translation_zh": "该制品保持原始来源句子不变。",
                    "context_zh": "这里强调证据保真。",
                    "language_notes_zh": "`unchanged` 表示未被修改。",
                }
            ]
        },
    )

    quote = merged["evidence_quotes"]["quotes"][0]
    assert quote["quote"] == dossier["evidence_quotes"]["quotes"][0]["quote"]
    assert quote["translation_zh"] == "该制品保持原始来源句子不变。"
    assert diagnostics == []


def test_source_reading_cli_writes_partial_manifest_without_inventing_translation(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "dossier.json"
    output_dir = tmp_path / "compiled"
    input_path.write_text(json.dumps(_source_dossier(), ensure_ascii=False), encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "compile_source_reading.py"),
            "--input",
            str(input_path),
            "--output-dir",
            str(output_dir),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    manifest = json.loads((output_dir / "source-reading.manifest.json").read_text(encoding="utf-8"))
    markdown = (output_dir / "source-reading.md").read_text(encoding="utf-8")
    assert manifest["status"] == "partial"
    assert "evidence_quotes[0]:missing_translation_zh" in manifest["diagnostics"]
    assert "该制品保持" not in markdown
    assert "The artifact keeps the original source sentence unchanged." in markdown


def test_unknown_total_source_coverage_is_reported_without_guessing_a_denominator() -> None:
    dossier = _source_dossier()
    dossier["evidence_quotes"]["quotes"][0]["translation_zh"] = "已核验翻译。"
    dossier["evidence_quotes"]["quotes"][0]["context_zh"] = "已核验语境。"
    dossier["source_reading_policy"] = {
        "privacy_scope": "public",
        "source_complete": False,
    }

    manifest = source_reading_manifest(dossier)
    markdown = render_source_reading_markdown(dossier)

    assert manifest["expected_segment_count"] is None
    assert manifest["status"] == "partial"
    assert "精读覆盖：1 个已核验段落；原文总段数待核验" in markdown
    assert "不会根据摘要或模型记忆补写" in markdown
    assert "**原文仍需补抓。**" in markdown
    assert "[!warning]" not in markdown
