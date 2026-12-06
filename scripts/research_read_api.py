#!/usr/bin/env python3
"""Explicit local offline read API, separate from the production runtime."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from getinfo.api.app import create_app
from getinfo.application.research import ResearchApplication


def prepare(root: Path, packet: dict) -> None:
    if root.exists():
        raise ValueError("fresh state root required; never overwrite an existing store")
    for dataset in ("grounded", "synthetic"):
        app = ResearchApplication.prepare_export(root / dataset, packet, dataset)
        app.close()


def read_app(root: Path):
    return create_app(research_services={
        d: (lambda dataset=d: ResearchApplication.connect(root / dataset, dataset))
        for d in ("grounded", "synthetic")})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--prepare-bundle", type=Path)
    parser.add_argument("--port", type=int, default=18766)
    args = parser.parse_args()
    if args.prepare_bundle:
        prepare(args.state_root, json.loads(args.prepare_bundle.read_text()))
    import uvicorn
    uvicorn.run(read_app(args.state_root), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
