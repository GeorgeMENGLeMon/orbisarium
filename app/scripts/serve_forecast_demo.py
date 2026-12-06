"""Serve the prepared three-source forecast Reader demo on loopback, without a model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
SUPPORT = Path.home() / "Library/Application Support/Orbisarium"
WORKSPACE = SUPPORT / "Demos/forecast-reader-v1"
ASSETS = SUPPORT / "DemoBuilds/forecast-reader-v1/webui"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5248)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Expected an unprivileged local port.")
    if WORKSPACE.resolve() != WORKSPACE or not (WORKSPACE / "data/runtime.sqlite").is_file():
        parser.error("Isolated data is not ready. Run scripts/prepare_forecast_demo.py first.")
    marker = WORKSPACE / "forecast-demo.json"
    if not marker.is_file() or not (ASSETS / "index.html").is_file():
        parser.error(f"Requires the prepared demo manifest and a separate WebUI build at {ASSETS}.")

    from fastapi.responses import FileResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles
    from getinfo.workbench.app import create_workbench_app
    import uvicorn

    app = create_workbench_app(WORKSPACE, start_worker=False, forecast_demo=True)
    article = next(source for source in json.loads(marker.read_text())["sources"] if source["key"] == "agent")
    entry = "/?" + urlencode({"workspace": "unified", "event": article["eventId"]})

    @app.get("/", include_in_schema=False)
    def reader_index(workspace: str = "", event: str = "", investigation: str = ""):
        if not (workspace or event or investigation):
            return RedirectResponse(entry)
        return FileResponse(ASSETS / "index.html")

    app.mount("/", StaticFiles(directory=ASSETS, html=True), name="forecast-reader-ui")
    print(f"Forecast Reader (no model): http://127.0.0.1:{args.port}/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
