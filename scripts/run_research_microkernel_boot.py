#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.microkernel.simulation import (
    BootArtifactReviewError,
    run_boot_simulation,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the complete Stage A Research OS microkernel boot route."
    )
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument(
        "--live-provider",
        action="store_true",
        help="Require real director and critic model calls with no simulation fallback.",
    )
    args = parser.parse_args()

    try:
        manifest = run_boot_simulation(
            args.output_root,
            live_provider=args.live_provider,
        )
    except BootArtifactReviewError as exc:
        print("status=failed_quality_gate")
        print(f"concern={exc}")
        return 1

    print(f"status={manifest.status}")
    print(f"simulation_only={str(manifest.simulation_only).lower()}")
    for path in manifest.output_paths:
        print(f"artifact={path}")

    if manifest.status == "blocked_model_unavailable":
        return 2
    if manifest.status != "completed_validated":
        return 1
    if not args.live_provider and not manifest.simulation_only:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
