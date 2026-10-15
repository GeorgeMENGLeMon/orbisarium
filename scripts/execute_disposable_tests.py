"""Operator-only preview/execute of an exact human-approved disposable test batch."""
import argparse
import json
import os
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from getinfo.runtime.disposable_execution import run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--sdk-proof", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    result = run(REPO, json.loads(args.batch.read_text()), json.loads(args.approval.read_text()),
                 REPO / "docs/operations/disposable-test-retention-v0.1.md", args.packet, args.sdk_proof,
                 args.output, execute=args.execute)
    print(json.dumps(result, indent=2))
