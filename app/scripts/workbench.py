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
    parser.add_argument("--research-root", type=Path,
                        help="Opt-in prepared GROUNDED research store; independent of Workbench DB")
    parser.add_argument("--prepare-research-bundle", type=Path,
                        help="Explicitly prepare a fresh research root from an audited export")
    parser.add_argument("--codex-worker-python", type=Path,
                        help="Opt-in isolated official Codex SDK environment; manual discovery, never scheduling")
    parser.add_argument("--seed-research-bundle", type=Path,
                        help="Explicitly seed audited GROUNDED references in the isolated Workbench journal")
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.codex_worker_python:
        protected = (Path.home() / ".local/share/getinformation/workbench").resolve()
        if root.is_relative_to(protected) or args.research_root or args.command not in ("start", "serve"):
            parser.error("discovery requires an isolated Workbench root, no separate --research-root, and start/serve")
        if not args.codex_worker_python.expanduser().is_file():
            parser.error("isolated worker Python does not exist")
    if args.seed_research_bundle:
        if not args.codex_worker_python:
            parser.error("explicit seed requires --codex-worker-python")
        from getinfo.discovery.materials import WorkspaceResearch
        from getinfo.workbench.store import WorkbenchStore

        WorkspaceResearch(WorkbenchStore(root)).seed(json.loads(args.seed_research_bundle.read_text()))
    if args.prepare_research_bundle:
        if not args.research_root or args.command not in ("start", "serve"):
            parser.error("preparation requires --research-root and start/serve")
        from getinfo.application.research import ResearchApplication

        research_root = args.research_root.expanduser().resolve()
        if research_root.exists():
            parser.error("research root must be fresh; existing stores are never overwritten")
        packet = json.loads(args.prepare_research_bundle.read_text())
        prepared = ResearchApplication.prepare_export(research_root / "grounded", packet, "grounded")
        prepared.close()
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
            command = [sys.executable, __file__, "serve", "--root", str(root), "--port", str(port)]
            if args.research_root:
                command += ["--research-root", str(args.research_root.expanduser().resolve())]
            if args.codex_worker_python:
                command += ["--codex-worker-python", str(args.codex_worker_python.expanduser().absolute())]
            process = subprocess.Popen(
                command,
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
            "model_calls": "manual_investigation_only" if args.codex_worker_python else False,
            "timers": False,
            "research_root": str(args.research_root.resolve()) if args.research_root else None,
            "research_dataset": "grounded" if args.research_root else None,
        }
        (root / "server.json").write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt, indent=2))
        return
    import uvicorn
    from fastapi.staticfiles import StaticFiles

    from getinfo.workbench.app import create_workbench_app

    services = {}
    if args.research_root:
        from getinfo.application.research import ResearchApplication

        research_root = args.research_root.expanduser().resolve()
        services["grounded"] = lambda: ResearchApplication.connect(research_root / "grounded", "grounded")
    app = create_workbench_app(root, research_services=services,
                              discovery_worker_python=args.codex_worker_python.expanduser().absolute() if args.codex_worker_python else None)
    app.mount("/", StaticFiles(directory=REPO / "webui/dist", html=True), name="workbench-ui")
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
