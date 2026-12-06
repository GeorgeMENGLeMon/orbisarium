#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.dossiers.golden_benchmark import (
    evaluate_golden_dossier_manifest,
    load_golden_dossier_cases,
)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _canonical_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def evaluate_manifest(
    *,
    case_id: str,
    manifest_path: Path,
    config_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    try:
        cases = load_golden_dossier_cases(config_path)
    except (OSError, TypeError, ValueError, KeyError):
        receipt = {
            "artifact_kind": "golden_dossier_evaluation",
            "artifact_mode": "invalid",
            "case_id": case_id,
            "status": "invalid",
            "blockers": ["golden_config_invalid_or_unreadable"],
            "live_acceptance": False,
        }
    else:
        if case_id not in cases:
            receipt = {
                "artifact_kind": "golden_dossier_evaluation",
                "artifact_mode": "invalid",
                "case_id": case_id,
                "status": "invalid",
                "blockers": ["golden_case_not_found"],
                "live_acceptance": False,
            }
        else:
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                receipt = {
                    "artifact_kind": "golden_dossier_evaluation",
                    "artifact_mode": "invalid",
                    "case_id": case_id,
                    "status": "invalid",
                    "blockers": ["manifest_invalid_or_unreadable"],
                    "live_acceptance": False,
                }
            else:
                if not isinstance(manifest, dict):
                    manifest = {}
                evaluation = evaluate_golden_dossier_manifest(manifest, case=cases[case_id])
                receipt = evaluation.to_dict()
                receipt["artifact_kind"] = "golden_dossier_evaluation"
                receipt["artifact_mode"] = str(manifest.get("mode") or "invalid")
    canonical_receipt = _canonical_payload(receipt)
    _write_json(output_path, canonical_receipt)
    return canonical_receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate a Golden Dossier manifest.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--config", default="config/golden-dossiers.yaml")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    receipt = evaluate_manifest(
        case_id=args.case,
        manifest_path=Path(args.manifest),
        config_path=Path(args.config),
        output_path=Path(args.output),
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if receipt["status"] in {"pass", "fixture_pass"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
