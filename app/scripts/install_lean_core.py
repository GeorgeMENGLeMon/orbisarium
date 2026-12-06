"""Install a fresh local bundle, never edit/copy credentials or reuse old venvs.

Run with the existing development Python; use --with-worker to install the isolated
SDK for deterministic validation only. The served app deliberately has no executor.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def install(destination: Path, source: Path | None, *, with_worker=False):
    from getinfo.core import allocated_size
    from getinfo.discovery.workspace import clone_workspace

    destination = destination.expanduser().absolute()
    if destination.exists():
        raise FileExistsError("Fresh destination required; incomplete installs are retained for inspection")
    if source and (destination.resolve().is_relative_to(source.resolve())
                   or source.resolve().is_relative_to(destination.resolve())):
        raise ValueError("Runtime and source workspace must not overlap")
    assets = REPO / "webui/dist"
    if not (assets / "index.html").is_file():
        raise FileNotFoundError("Build webui before installation")
    destination.mkdir(parents=True, mode=0o700)
    backend = destination / "backend"
    venv.create(backend, with_pip=True)
    python = backend / "bin/python"
    run = lambda command: subprocess.run(command, check=True)
    # Build in disposable staging so pre-existing developer egg-info is untouched.
    with tempfile.TemporaryDirectory(prefix="getinfo-wheel-") as staging:
        stage = Path(staging)
        shutil.copyfile(REPO / "pyproject.toml", stage / "pyproject.toml")
        shutil.copytree(REPO / "src/getinfo", stage / "src/getinfo",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        run([str(python), "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(stage / "wheels"), str(stage)])
        wheel, = (stage / "wheels").glob("*.whl")
        wheel_hash = hashlib.sha256(wheel.read_bytes()).hexdigest()
        run([str(python), "-m", "pip", "install", str(wheel)])
    shutil.copytree(assets, destination / "ui")
    restore = clone_workspace(source, destination / "state") if source else None
    if with_worker:
        worker = destination / "worker"
        venv.create(worker, with_pip=True)
        requirements = [line for line in (REPO / "requirements-codex-discovery.txt").read_text().splitlines()
                        if line and not line.startswith(("#", "Pillow", "pypdf"))]
        run([str(worker / "bin/python"), "-m", "pip", "install", *requirements])
    for name in ("backend", "worker"):
        env = destination / name
        if env.exists():
            versions = subprocess.check_output([str(env / "bin/python"), "-m", "pip", "freeze"], text=True)
            (destination / f"{name}-installed.txt").write_text(versions)
    receipt = {"format": "lean-core.v0.1", "sourceCommit": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
        "sourceTreeDirty": bool(subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO)),
        "wheelSha256": wheel_hash, "restore": restore,
        "nativeExecutionEnabled": False, "nativeSessionCreated": False, "automaticScheduling": False,
        "parts": {name: allocated_size(destination / name) for name in ("backend", "worker", "ui", "state")},
        "total": allocated_size(destination), "independentBackup": False}
    (destination / "install-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--clone-from", type=Path)
    parser.add_argument("--with-worker", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(install(args.destination, args.clone_from, with_worker=args.with_worker), indent=2))


if __name__ == "__main__":
    main()
