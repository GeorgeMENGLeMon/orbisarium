#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.collectors.target_radar import quality_gate_target_radar_events  # noqa: E402
from getinfo.intelligence.target_radar import bind_target_radar_activity  # noqa: E402
from getinfo.intelligence.target_radar_analysis import (  # noqa: E402
    analyze_target_radar_daily,
)
from getinfo.reporting.target_radar import build_target_radar_daily_report  # noqa: E402
from getinfo.runtime.env import load_runtime_env_files  # noqa: E402
from getinfo.utils import write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Resume Target Radar after collection without invoking any collector. "
            "It repairs rejected captures, rebinds activity, reruns analysis, and rebuilds the report."
        )
    )
    parser.add_argument("--database", required=True)
    parser.add_argument("--artifact-dir", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--now", default=None)
    parser.add_argument("--selection-minimum", type=int, default=15)
    parser.add_argument("--selection-limit", type=int, default=20)
    parser.add_argument("--env-file", default=None)
    args = parser.parse_args()

    if args.env_file:
        os.environ["GETINFO_ENV_FILE"] = str(Path(args.env_file).expanduser().resolve())
    load_runtime_env_files(repo_root=ROOT)

    database = Path(args.database).expanduser().resolve()
    artifact_dir = Path(args.artifact_dir).expanduser().resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        quality = quality_gate_target_radar_events(
            connection,
            run_id=args.run_id,
        )
        binding = bind_target_radar_activity(connection)
        analysis = analyze_target_radar_daily(
            connection,
            artifact_dir=artifact_dir,
            run_id=f"{args.run_id}-post-collection",
            now=args.now,
            selection_limit=args.selection_limit,
            selection_minimum=args.selection_minimum,
        )
        report = build_target_radar_daily_report(
            connection,
            artifact_dir=artifact_dir,
            now=args.now,
            analysis=analysis,
            selection_limit=args.selection_limit,
            selection_minimum=args.selection_minimum,
        )
    finally:
        connection.close()

    status = "passed" if quality["status"] == "pass" and report["status"] == "pass" else "partial"
    receipt = {
        "status": status,
        "runId": args.run_id,
        "database": str(database),
        "qualityGate": quality,
        "binding": binding,
        "analysisStatus": analysis.get("analysisStatus"),
        "providerStatus": analysis.get("providerStatus"),
        "snapshotStatus": report.get("status"),
        "qualifiedActivityCount": report.get("qualifiedActivityCount"),
        "selectedActivityCount": report.get("selectedActivityCount"),
        "retainedOutsideBriefCount": report.get("retainedOutsideBriefCount"),
        "reportPaths": {
            "json": report.get("jsonPath"),
            "markdown": report.get("markdownPath"),
            "html": report.get("htmlPath"),
        },
        "collectionInvoked": False,
    }
    write_json(artifact_dir / "target-radar-post-collection-receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
