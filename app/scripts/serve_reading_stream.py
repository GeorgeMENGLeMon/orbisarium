"""Launch the isolated public-source reader. Pass --build to build its private UI bundle."""
import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

def approved_project_key(path):
    # Read only the Platform helper's local destination, never shell profiles,
    # another checkout, or a browser-exposed Vite variable.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("The approved project .env.local must be a private, unlinked file owned by this account")
        values = [s.partition("=")[2] for line in file if (s := line.rstrip("\r\n").removeprefix("export ")).startswith("OPENAI_API_KEY=")]
    if len(values) != 1 or not values[0].startswith("sk-proj-") or any(c.isspace() for c in values[0]):
        raise ValueError("Expected one Platform project key in .env.local")
    return values[0]


def build_app(assets, *, api_key=None, rss_replay=False, reading_ollama=False, openai_proxy_port=None):
    from fastapi import HTTPException
    from fastapi.responses import FileResponse, HTMLResponse
    from typing import Literal
    from fastapi.staticfiles import StaticFiles
    from getinfo.workbench.app import create_workbench_app
    from getinfo.workbench.reading_stream import workspace_path
    from getinfo.workbench.publisher_snapshot import SNAPSHOT_CSP, snapshot_file

    app = create_workbench_app(workspace_path(), start_worker=False, reading_stream_demo=True,
                               approved_reading_project_key=api_key, rss_replay=rss_replay, reading_ollama=reading_ollama,
                               reading_openai_proxy_port=openai_proxy_port)

    @app.get("/api/v1/workbench/reading-stream/publisher-layout/{version_id}", include_in_schema=False)
    def publisher_layout(version_id: str, theme: Literal["light", "dark"] = "light"):
        path = snapshot_file(workspace_path(), version_id)
        if not path.is_file():
            raise HTTPException(404, "No saved layout for this version")
        page = path.read_text(encoding="utf-8").replace('class="publisher-theme"', f'class="{theme}" data-theme="{theme}"', 1)
        return HTMLResponse(page, headers={"Content-Security-Policy": SNAPSHOT_CSP,
                                           "Referrer-Policy": "no-referrer", "X-DNS-Prefetch-Control": "off"})

    @app.get("/", include_in_schema=False)
    def reader():
        return FileResponse(assets / "reading-stream.html")

    app.mount("/", StaticFiles(directory=assets), name="reading-stream-ui")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5251)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--public-copy", action="store_true", help="independent workspace seeded only from saved public originals")
    parser.add_argument("--rss-replay", action="store_true", help="replay reviewed Lil'Log metadata in an independent public copy, offline")
    parser.add_argument("--publisher-layout", action="store_true", help="prepare the reviewed publisher layout before opening the public copy")
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--openai-agent", action="store_true", help="enable the metered search/open tool loop using only the private project key")
    models.add_argument("--ollama-agent", action="store_true", help="use the installed local Ollama model for search/open decisions")
    parser.add_argument("--openai-proxy-port", type=int, help="optional loopback HTTPS CONNECT port; never a different API origin")
    args = parser.parse_args()
    import uvicorn

    if not 1024 <= args.port < 65536:
        parser.error("Use an unprivileged local port")
    if args.openai_proxy_port is not None and (not args.openai_agent or not 1024 <= args.openai_proxy_port < 65536):
        parser.error("--openai-proxy-port requires --openai-agent and an unprivileged proxy port")
    build_name = "reading-stream-v1" if args.port == 5251 else f"reading-stream-v1-{args.port}"
    if args.rss_replay:
        from getinfo.workbench import reading_library
        if not args.public_copy or args.port in reading_library.REPLAY_RESERVED_PORTS:
            parser.error("--rss-replay requires --public-copy and a port other than 5251 or 5254")
        if args.openai_agent or args.publisher_layout or args.ollama_agent:
            parser.error("--rss-replay cannot use --openai-agent, --ollama-agent, or --publisher-layout")
        build_name = f"{reading_library.REPLAY_BUILD_PREFIX}{args.port}"
    if args.publisher_layout and (not args.public_copy or args.port == 5251):
        parser.error("--publisher-layout requires an independent --public-copy port")
    if (args.openai_agent or args.ollama_agent) and (not args.public_copy or args.port in {5251, 5254, 5255}):
        parser.error("Model-assisted search requires an independent --public-copy port")
    api_key = approved_project_key(ROOT / ".env.local") if args.openai_agent else None
    # Independent preview ports must not replace assets under an already-running API.
    build_dir = Path.home() / "Library/Application Support/Orbisarium/DemoBuilds" / build_name
    assets = build_dir / "webui"
    if assets.resolve() != assets:
        parser.error("Refusing to use linked build directories")
    if args.rss_replay:
        replay_home = build_dir / reading_library.REPLAY_HOME_NAME
        if not reading_library.is_replay_home(replay_home):
            parser.error("--rss-replay requires a home outside existing preview homes")
        for path in build_dir.rglob("*"):
            info = path.lstat()
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                parser.error("Refusing to use linked replay build or home files")
    if args.build:
        subprocess.run(["npm", "run", "typecheck"], cwd=ROOT / "webui", check=True)
        subprocess.run(["node", "--input-type=module", "-e",
                        "import {build} from 'vite'; await build({build:{outDir:process.argv[1],"
                        "rolldownOptions:{input:'reading-stream.html'}}});", str(assets)],
                       cwd=ROOT / "webui", check=True)
    if not (assets / "reading-stream.html").is_file():
        parser.error("Pass --build to build the dedicated reading UI first")
    if args.public_copy:
        from getinfo.workbench.publisher_hero import copy_publisher_hero
        from getinfo.workbench.reading_stream import workspace_path
        from prepare_stream_demo import INDEXES, URLS
        source = workspace_path()
        # Keep the existing Reader and its unsaved work open. Never copy its SQLite file.
        os.environ["HOME"] = str(replay_home if args.rss_replay else build_dir / "public-review-home")
        dest = workspace_path()
        if not (dest / "stream-sources.json").exists():
            (dest / "originals").mkdir(parents=True, exist_ok=True)
            for name in [*INDEXES, *(key + ".html" for key in URLS)]:
                shutil.copyfile(source / "originals" / name, dest / "originals" / name)
            (dest / "logos").mkdir(exist_ok=True)
            for key in URLS:
                logo = source / "logos" / (key + ".png")
                if logo.is_file():
                    shutil.copyfile(logo, dest / "logos" / logo.name)
            subprocess.run([sys.executable, str(ROOT / "scripts/prepare_stream_demo.py"), "--offline"], check=True)
        copy_publisher_hero(source, dest)
        if args.publisher_layout:
            from prepare_publisher_layout import prepare
            prepare(dest)
    uvicorn.run(build_app(assets, api_key=api_key, rss_replay=args.rss_replay, reading_ollama=args.ollama_agent,
                          openai_proxy_port=args.openai_proxy_port),
                host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
