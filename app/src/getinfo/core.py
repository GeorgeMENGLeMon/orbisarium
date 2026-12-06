"""Installed local Workbench entry point; no repository, Node or native session required."""

import argparse
import json
import os
from pathlib import Path


def allocated_size(root: Path) -> dict:
    seen = set()
    result = {"allocatedBytes": 0, "logicalBytes": 0, "regularFiles": 0, "symlinks": 0}
    for parent, directories, files in os.walk(root, followlinks=False):
        for name in [".", *directories, *files]:
            path = Path(parent) / name
            stat = path.lstat()
            key = (stat.st_dev, stat.st_ino)
            if key in seen:
                continue
            seen.add(key)
            result["allocatedBytes"] += stat.st_blocks * 512
            if path.is_symlink():
                result["symlinks"] += 1
            elif path.is_file():
                result["logicalBytes"] += stat.st_size
                result["regularFiles"] += 1
    return result


def build_app(root: Path, assets: Path, *, collection=False, local_workpad=False):
    from fastapi.staticfiles import StaticFiles
    from getinfo.workbench.app import create_workbench_app

    if not (assets / "index.html").is_file():
        raise ValueError("Built frontend index.html required; no development-server fallback")
    if local_workpad and collection:
        raise ValueError('Local workpad cannot enable collection')
    app = create_workbench_app(root, discovery_read_only=True, public_collection=collection,
                              local_workpad=local_workpad)
    if local_workpad:
        from fastapi import Request
        from fastapi.responses import FileResponse, RedirectResponse

        @app.get('/')
        def workpad_index(request: Request, mode: str = ''):
            if mode != 'local':
                return RedirectResponse('/?' + request.url.include_query_params(mode='local').query)
            return FileResponse(assets / 'index.html')
    app.mount("/", StaticFiles(directory=assets, html=True), name="workbench-ui")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("serve", "handoff", "measure"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--port", type=int, default=5181)
    parser.add_argument("--collection", action="store_true", help="One bounded bootstrap in a new public workspace, then manual refresh only")
    parser.add_argument('--workpad', action='store_true', help='Manual local research notes; no collection or models')
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    if args.command == "measure":
        print(json.dumps(allocated_size(root), indent=2))
    elif args.command == "handoff":
        if not args.run_id or not (root / "data/runtime.sqlite").is_file():
            parser.error("handoff requires an existing workspace and --run-id")
        from getinfo.discovery.investigations import Investigations
        from getinfo.workbench.store import WorkbenchStore
        print(Investigations(WorkbenchStore(root)).handoff(args.run_id))
    else:
        if not args.assets or not 1024 <= args.port <= 65535:
            parser.error("serve requires --assets and an unprivileged valid --port")
        if args.workpad and (args.collection or not (root / 'data/runtime.sqlite').is_file()):
            parser.error('--workpad requires an existing workspace and cannot use --collection')
        import uvicorn
        uvicorn.run(build_app(root, args.assets.expanduser().resolve(), collection=args.collection,
                             local_workpad=args.workpad), host="127.0.0.1",
                    port=args.port, access_log=False)


if __name__ == "__main__":
    main()
