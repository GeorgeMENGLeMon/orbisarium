#!/usr/bin/env bash
set -euo pipefail

python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python scripts/preflight.py --contract contracts/daily.yaml
