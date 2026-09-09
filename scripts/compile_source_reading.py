#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.reporting.source_reading import (
    apply_source_reading_translations,
    render_source_reading_markdown,
    source_reading_manifest,
    source_reading_policy,
    source_reading_translation_items,
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _translate_missing(
    dossier: dict[str, Any],
    *,
    mode: str,
    artifact_dir: Path,
    run_id: str,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    items = source_reading_translation_items(dossier)
    if not items:
        return dossier, {"status": "not_needed"}, []

    from getinfo.intelligence.ai_agents import run_ai_json_agent

    policy = source_reading_policy(dossier)
    result = run_ai_json_agent(
        agent_id="source_reading_translator",
        task=(
            "Translate every supplied verified source segment into natural, faithful Chinese. "
            "Keep technical names and numerical claims exact. Add concise Chinese context and "
            "optional English-reading notes. Match strictly by evidence_id. Never rewrite, "
            "complete, or reconstruct source_text, and never create a segment that was not supplied."
        ),
        evidence_pack={
            "privacy_scope": policy.privacy_scope,
            "source_segments": items,
            "source_truth_rules": [
                "source_text is immutable",
                "all output items must match a supplied evidence_id",
                "missing source text remains missing",
            ],
        },
        output_contract={
            "translations": [
                {
                    "evidence_id": "source evidence id",
                    "translation_zh": "faithful Chinese translation",
                    "context_zh": "brief Chinese context",
                    "language_notes_zh": "optional English reading note",
                }
            ]
        },
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=mode,
        fallback={"translations": []},
        timeout=180.0,
    )
    merged, diagnostics = apply_source_reading_translations(dossier, result)
    ai_receipt = result.get("_ai") if isinstance(result.get("_ai"), dict) else {}
    return merged, dict(ai_receipt), diagnostics


def compile_source_reading(
    *,
    input_path: Path,
    output_dir: Path,
    translate_missing: bool,
    mode: str,
    artifact_dir: Path,
    run_id: str,
) -> dict[str, Any]:
    dossier = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(dossier, dict):
        raise ValueError("input dossier must be a JSON object")

    ai_receipt: dict[str, Any] = {"status": "not_requested"}
    merge_diagnostics: list[str] = []
    if translate_missing:
        dossier, ai_receipt, merge_diagnostics = _translate_missing(
            dossier,
            mode=mode,
            artifact_dir=artifact_dir,
            run_id=run_id,
        )

    manifest = source_reading_manifest(dossier)
    manifest["compiler_version"] = 1
    manifest["input_path"] = str(input_path)
    manifest["ai_receipt"] = ai_receipt
    manifest["diagnostics"] = sorted(
        set([*manifest.get("diagnostics", []), *merge_diagnostics])
    )
    if manifest["diagnostics"]:
        manifest["status"] = "partial"

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "source-reading.md").write_text(
        render_source_reading_markdown(dossier) + "\n",
        encoding="utf-8",
    )
    _write_json(output_dir / "source-reading.dossier.json", dossier)
    _write_json(output_dir / "source-reading.manifest.json", manifest)
    return manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compile verified source segments into an auditable reader close-reading block."
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--translate-missing", action="store_true")
    parser.add_argument("--mode", default="dynamic")
    parser.add_argument("--artifact-dir", type=Path)
    parser.add_argument("--run-id")
    return parser


def main() -> int:
    args = _parser().parse_args()
    run_id = args.run_id or datetime.now(UTC).strftime("source-reading-%Y%m%dT%H%M%SZ")
    artifact_dir = args.artifact_dir or args.output_dir / "ai"
    manifest = compile_source_reading(
        input_path=args.input,
        output_dir=args.output_dir,
        translate_missing=args.translate_missing,
        mode=args.mode,
        artifact_dir=artifact_dir,
        run_id=run_id,
    )
    print(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
    return 0 if manifest.get("status") == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
