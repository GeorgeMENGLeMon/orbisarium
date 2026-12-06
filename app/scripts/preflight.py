#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

from getinfo.pipeline.preflight import run_preflight
from getinfo.utils import load_data


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", required=True)
    args = parser.parse_args()
    contract = load_data(args.contract)
    checks = run_preflight(contract)
    print(json.dumps({"status": "pass", "checks": checks}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
