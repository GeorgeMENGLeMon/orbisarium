"""Serve the real built WebUI on an isolated copy, never capture or run agents."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--assets", type=Path, default=ROOT / "webui/dist")
    parser.add_argument("--port", type=int, default=5213)
    args = parser.parse_args()
    source, workspace = args.source.resolve(), args.workspace.resolve()
    if not workspace.is_relative_to(ROOT / "artifacts/runs"):
        parser.error("Acceptance copies must stay in ignored artifacts/runs")
    if source == workspace or workspace.is_relative_to(source) or source.is_relative_to(workspace):
        parser.error("Use independent source and acceptance directories")
    if not (args.assets / "index.html").is_file():
        parser.error("Build the actual webui first")
    source_db = source / "data/runtime.sqlite"
    if not source_db.is_file():
        parser.error("Source Workbench database missing")
    workspace.mkdir(parents=True, exist_ok=True)
    if not (workspace / "data/runtime.sqlite").exists():
        (workspace / "data").mkdir(exist_ok=True)
        with sqlite3.connect(source_db.as_uri()+"?mode=ro", uri=True) as read:
            with sqlite3.connect(workspace / "data/runtime.sqlite") as write:
                read.backup(write)
        shutil.copytree(source / "data/source-objects", workspace / "data/source-objects")
    from getinfo.application.research import ResearchApplication
    from getinfo.workbench.app import create_workbench_app
    from fastapi.staticfiles import StaticFiles
    import uvicorn
    prepared = workspace / "prepared/grounded"
    if not (prepared / "data/slice.sqlite").is_file():
        packet = json.loads((ROOT / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
        app = ResearchApplication.prepare_export(prepared, packet, "grounded")
        app.close()
    app = create_workbench_app(workspace, start_worker=False, research_services={
        "grounded": lambda: ResearchApplication.connect(prepared, "grounded")
    })
    app.mount("/", StaticFiles(directory=args.assets.resolve(), html=True))
    print(json.dumps({"ui":"actual webui/dist", "copy":str(workspace),
        "sourceDbSha256":hashlib.sha256(source_db.read_bytes()).hexdigest(),
        "workers":False,"agents":False,"collection":False}), flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)

if __name__ == "__main__":
    main()
