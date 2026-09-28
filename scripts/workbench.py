#!/usr/bin/env python3
"""Local Workbench launcher. Explicit starts and imports, never a scheduler."""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "serve", "import-archive", "import-library"))
    parser.add_argument(
        "--root", type=Path, default=Path.home() / ".local/share/getinformation/workbench"
    )
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--archive-root", type=Path)
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.command == "import-library":
        from getinfo.workbench.store import WorkbenchStore

        report = WorkbenchStore(root).import_library(repo_root=REPO)
        print(json.dumps({k: v if not isinstance(v, list) else len(v) for k, v in report.items()}, indent=2))
        return
    if args.command == "import-archive":
        if not args.database or not args.archive_root:
            parser.error("--database and --archive-root required")
        from getinfo.workbench.archive import import_archive
        from getinfo.workbench.store import WorkbenchStore

        report = import_archive(WorkbenchStore(root), args.database, args.archive_root)
        path = root / "archive-import-receipt.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({k: v for k, v in report.items() if k != "records"}, ensure_ascii=False))
        print(f"Receipt: {path}")
        return
    if args.command == "start":
        subprocess.run(["npm", "run", "build"], cwd=REPO / "webui", check=True)
        port = args.port
        while port < args.port + 100:
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", port))
                    break
                except OSError:
                    port += 1
        if port == args.port + 100:
            raise RuntimeError("No free local port")
        with (root / "server.log").open("ab") as log:
            process = subprocess.Popen(
                [sys.executable, __file__, "serve", "--root", str(root), "--port", str(port)],
                cwd=REPO,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        url = f"http://127.0.0.1:{port}"
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError(f"Server exited; inspect {root / 'server.log'}")
            try:
                with urlopen(url + "/api/v1/workbench/timeline", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError(f"Server not ready; inspect {root / 'server.log'}")
        receipt = {
            "pid": process.pid,
            "url": url,
            "root": str(root),
            "model_calls": False,
            "timers": False,
        }
        (root / "server.json").write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt, indent=2))
        return
    import uvicorn
    from fastapi.staticfiles import StaticFiles

    from getinfo.workbench.app import create_workbench_app

    app = create_workbench_app(root)
    app.mount("/", StaticFiles(directory=REPO / "webui/dist", html=True), name="workbench-ui")
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
