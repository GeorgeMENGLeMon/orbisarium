"""Reproduce the old deterministic test scopes at the backend proof's exact Git ref."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import xml.etree.ElementTree as ET

REPO = Path(__file__).resolve().parents[1]


def replay(python: Path, packet: Path, output: Path):
    revision = json.loads((packet / "replay-backend-receipt.json").read_text())["base_sha"]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    archive = subprocess.check_output(["git", "archive", revision], cwd=REPO)
    with tempfile.TemporaryDirectory(prefix="getinfo-sdk-replay-") as temporary:
        tree = Path(temporary)
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            source.extractall(tree, filter="data")
        env = {k: v for k, v in os.environ.items() if not k.endswith(("API_KEY", "TOKEN", "DATABASE_URL"))}
        env["PYTHONPATH"] = str(tree / "src")
        with (output / "replay-sdk.log").open("w") as log:
            result = subprocess.run([str(python.absolute()), "-m", "pytest", "-q",
                "tests/test_research_agent_sdk.py", "tests/test_cpa_tool_acceptance.py",
                "--basetemp", str(tree / "scratch"), "--junitxml", str(output / "replay-sdk.xml"),
                "-p", "no:cacheprovider"], cwd=tree, env=env, stdout=log, stderr=subprocess.STDOUT)
        cases = list(ET.parse(output / "replay-sdk.xml").getroot().iter("testcase"))
        receipt = {"base_sha": revision, "exit_code": result.returncode, "tests": len(cases),
                   "provider_calls": 0, "native_sessions": 0,
                   "skipped": sum(case.find("skipped") is not None for case in cases),
                   "failed": [case.attrib for case in cases if case.find("failure") is not None or case.find("error") is not None],
                   "test_scopes": sorted(p.name for p in (tree / "scratch").iterdir() if p.is_dir() and not p.is_symlink())
                                  if (tree / "scratch").exists() else []}
        (output / "replay-sdk-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps({k: v for k, v in receipt.items() if k != "test_scopes"}, indent=2))
        if result.returncode:
            raise RuntimeError("Deterministic replay failed; inspect retained log")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    replay(args.python, args.packet, args.output)
