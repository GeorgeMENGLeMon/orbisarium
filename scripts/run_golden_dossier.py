#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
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
from getinfo.dossiers.golden_runtime import finalize_golden_dossier_run
from getinfo.harness.formal_review_executor import (
    build_production_formal_revision_executor,
)
from getinfo.harness.invocation_journal import GovernedInvocationJournal


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _blocked_live_manifest(case_id: str, dossier_id: str | None, blocker: str) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "case_id": case_id,
        "dossier_id": dossier_id or "",
        "mode": "live",
        "manifest_origin": "persisted_runtime",
        "build_receipt": {"status": "blocked", "blockers": [blocker]},
    }


def _load_lawful_fixture(path: Path, case_id: str) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("fixture_manifest_invalid")
    if manifest.get("mode") != "fixture" or manifest.get("manifest_origin") != "fixture":
        raise ValueError("fixture_manifest_origin_required")
    if manifest.get("case_id") != case_id:
        raise ValueError("fixture_case_mismatch")
    forbidden_keys = {
        "api_key",
        "authorization",
        "cookie",
        "document_text",
        "full_text",
        "original_text",
        "password",
        "private_source_text",
        "raw_text",
        "secret",
        "token",
    }

    def contains_forbidden(value: Any) -> bool:
        if isinstance(value, dict):
            for key, item in value.items():
                normalized = str(key).strip().lower().replace("-", "_")
                if normalized in forbidden_keys or contains_forbidden(item):
                    return True
        elif isinstance(value, list):
            return any(contains_forbidden(item) for item in value)
        return False

    if contains_forbidden(manifest):
        raise ValueError("fixture_private_or_secret_content_forbidden")
    return manifest


def run_golden_dossier(
    *,
    case_id: str,
    mode: str,
    output_root: Path,
    config_path: Path,
    profile: str | None = None,
    state_db: Path | None = None,
    dossier_id: str | None = None,
    fixture_path: Path | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    stable_run_id = run_id or (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid.uuid4().hex[:8]
    )
    run_dir = output_root / case_id / stable_run_id
    if run_dir.exists():
        run_dir = output_root / case_id / f"{stable_run_id}_{uuid.uuid4().hex[:8]}"
    try:
        cases = load_golden_dossier_cases(config_path)
    except (OSError, TypeError, ValueError, KeyError):
        cases = {}
        config_valid = False
    else:
        config_valid = True

    persisted_evaluation: dict[str, Any] | None = None
    producer_diagnostics: dict[str, Any] | None = None
    if not config_valid:
        manifest = {
            "schemaVersion": 1,
            "case_id": case_id,
            "dossier_id": dossier_id or "",
            "mode": mode,
            "manifest_origin": "invalid",
            "build_receipt": {"status": "blocked", "blockers": ["golden_config_invalid_or_unreadable"]},
        }
    elif case_id not in cases:
        manifest = {
            "schemaVersion": 1,
            "case_id": case_id,
            "dossier_id": dossier_id or "",
            "mode": mode,
            "manifest_origin": "invalid",
            "build_receipt": {"status": "blocked", "blockers": ["golden_case_not_found"]},
        }
    elif mode == "fixture":
        selected_fixture = fixture_path or (
            ROOT / "tests" / "fixtures" / "golden" / f"{case_id}.complete.json"
        )
        try:
            manifest = _load_lawful_fixture(selected_fixture, case_id)
        except (OSError, ValueError) as error:
            manifest = {
                "schemaVersion": 1,
                "case_id": case_id,
                "dossier_id": "",
                "mode": "fixture",
                "manifest_origin": "fixture",
                "build_receipt": {"status": "blocked", "blockers": [str(error)]},
            }
    elif mode == "live":
        if run_id is None:
            manifest = _blocked_live_manifest(
                case_id,
                dossier_id,
                "run_id_required_for_live",
            )
        elif state_db is None:
            manifest = _blocked_live_manifest(case_id, dossier_id, "state_db_required")
        elif not state_db.is_file():
            manifest = _blocked_live_manifest(case_id, dossier_id, "state_db_not_found")
        else:
            try:
                with sqlite3.connect(state_db) as conn:
                    if not dossier_id:
                        manifest = _blocked_live_manifest(case_id, dossier_id, "dossier_id_required")
                    else:
                        runtime_dir = run_dir / "runtime"
                        formal_executor = None
                        integrity_key = str(
                            os.environ.get("GETINFO_HARNESS_INTEGRITY_KEY") or ""
                        ).encode("utf-8")
                        if integrity_key:
                            try:
                                formal_executor = (
                                    build_production_formal_revision_executor(
                                        config_path=ROOT
                                        / "config"
                                        / "research-agents.yaml",
                                        invocation_journal=GovernedInvocationJournal(
                                            runtime_dir
                                            / "governance"
                                            / "invocations.jsonl",
                                            integrity_key,
                                        ),
                                    )
                                )
                            except (OSError, TypeError, ValueError, KeyError):
                                formal_executor = None
                        finalized = finalize_golden_dossier_run(
                            conn,
                            run_id=stable_run_id,
                            case_id=case_id,
                            dossier_id=dossier_id,
                            artifact_dir=runtime_dir,
                            config_path=config_path,
                            formal_revision_executor=formal_executor,
                        )
                        manifest = dict(finalized["manifest"])
                        persisted_evaluation = dict(finalized["evaluation"])
                        producer_diagnostics = dict(
                            finalized.get("producer_diagnostics") or {}
                        )
            except sqlite3.DatabaseError:
                manifest = _blocked_live_manifest(case_id, dossier_id, "state_db_invalid")
            except (OSError, TypeError, ValueError, KeyError):
                manifest = _blocked_live_manifest(case_id, dossier_id, "live_manifest_build_failed")
    else:
        manifest = {
            "schemaVersion": 1,
            "case_id": case_id,
            "dossier_id": dossier_id or "",
            "mode": mode,
            "manifest_origin": "invalid",
            "build_receipt": {"status": "blocked", "blockers": ["mode_invalid"]},
        }

    _write_json(run_dir / "manifest.json", manifest)
    if not config_valid:
        evaluation = {
            "case_id": case_id,
            "dossier_id": str(manifest.get("dossier_id") or ""),
            "status": "invalid",
            "blockers": ["golden_config_invalid_or_unreadable"],
            "live_acceptance": False,
        }
    elif persisted_evaluation is not None:
        evaluation = dict(persisted_evaluation)
    elif case_id in cases:
        evaluation = evaluate_golden_dossier_manifest(
            manifest,
            case=cases[case_id],
        ).to_dict()
    else:
        evaluation = {
            "case_id": case_id,
            "dossier_id": str(manifest.get("dossier_id") or ""),
            "status": "invalid",
            "blockers": ["golden_case_not_found"],
            "live_acceptance": False,
        }
    evaluation["artifact_kind"] = "golden_dossier_evaluation"
    evaluation["artifact_mode"] = str(manifest.get("mode") or "invalid")
    if profile:
        evaluation["profile"] = profile
    _write_json(run_dir / "evaluation.json", evaluation)
    run_receipt = json.loads(json.dumps(evaluation, ensure_ascii=False, sort_keys=True))
    run_receipt["run_id"] = stable_run_id
    if producer_diagnostics is not None:
        run_receipt["producer_diagnostics"] = producer_diagnostics
    build_blockers = list(manifest.get("build_receipt", {}).get("blockers") or [])
    run_receipt["evaluation_blockers"] = list(evaluation.get("blockers") or [])
    run_receipt["build_blockers"] = build_blockers
    if build_blockers:
        run_receipt["blocking_stage"] = "manifest_build"
    elif run_receipt.get("blockers"):
        run_receipt["blocking_stage"] = "golden_evaluation"
    else:
        run_receipt["blocking_stage"] = "complete"
    return run_receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a Golden Dossier fixture or live evaluation.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--mode", required=True, choices=("fixture", "live"))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--output", required=True, help="Artifact root directory")
    parser.add_argument("--config", default="config/golden-dossiers.yaml")
    parser.add_argument("--state-db", default=None)
    parser.add_argument("--dossier-id", default=None)
    parser.add_argument("--fixture", default=None)
    parser.add_argument(
        "--run-id",
        default=None,
        help="Existing persisted pipeline run id; required for live mode",
    )
    args = parser.parse_args()
    receipt = run_golden_dossier(
        case_id=args.case,
        mode=args.mode,
        output_root=Path(args.output),
        config_path=Path(args.config),
        profile=args.profile,
        state_db=Path(args.state_db) if args.state_db else None,
        dossier_id=args.dossier_id,
        fixture_path=Path(args.fixture) if args.fixture else None,
        run_id=args.run_id,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if receipt["status"] in {"pass", "fixture_pass"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
