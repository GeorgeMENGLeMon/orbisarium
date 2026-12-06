#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.information_neuron_activation_acceptance import (
    run_information_neuron_activation_acceptance,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate activated information neurons can create source-universe gap expansion tasks."
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_information_neuron_activation_acceptance(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
