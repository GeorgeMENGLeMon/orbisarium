#!/usr/bin/env python3
"""Foreground, loopback-only manual reading/research-note entry. Never imports data."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import socket
import sys
import threading
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def matching_workpad(port, root):
    try:
        with urlopen(f'http://127.0.0.1:{port}/api/v1/workbench/workpad/capabilities', timeout=.5) as response:
            value = json.loads(response.read(8192))
        expected = hashlib.sha256(str(root).encode()).hexdigest()[:24]
        return value.get('enabled') is True and value.get('workspaceId') == expected and value.get('modelCalls') is False
    except (OSError, ValueError):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT / 'output/local-workpad/user-workspace')
    parser.add_argument('--assets', type=Path, default=ROOT / 'webui/dist')
    parser.add_argument('--port', type=int, default=5186)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args(argv)
    root, assets = args.root.expanduser().resolve(), args.assets.expanduser().resolve()
    if not (root / 'data/runtime.sqlite').is_file():
        parser.error('Existing local workspace required. Pass --root; no automatic import or demo fallback.')
    if not (assets / 'index.html').is_file():
        parser.error('Build webui first (npm ci && npm run build); no automatic download or build.')
    if not 1024 <= args.port <= 65435:
        parser.error('Use an unprivileged port between 1024 and 65435')
    for port in range(args.port, args.port + 100):
        if matching_workpad(port, root):
            url = f'http://127.0.0.1:{port}/?mode=local'
            if not matching_ui(url, assets):
                parser.error(f'Workspace is already served on {port} with different UI assets; stop that instance explicitly before switching.')
            print(f'{url} (same local workspace already running)', flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                continue
        break
    else:
        parser.error('No free local port; existing services were not stopped')
    from getinfo.core import build_app
    import uvicorn

    app = build_app(root, assets, local_workpad=True)
    url = f'http://127.0.0.1:{port}/?mode=local'
    print('Local manual research workpad: existing sources, private notes; no models or collection.', flush=True)
    print(url, flush=True)
    print('Keep this terminal open. Ctrl+C stops the server. Data stays in the chosen local workspace.', flush=True)
    if not args.no_browser:
        def opened():
            for _ in range(50):
                if matching_workpad(port, root):
                    webbrowser.open(url)
                    return
                time.sleep(.1)
        threading.Thread(target=opened, daemon=True).start()
    try:
        uvicorn.run(app, host='127.0.0.1', port=port, access_log=False)
    except KeyboardInterrupt:
        print('Local workpad stopped. Saved data remains local.')
    return 0


def matching_ui(url, assets):
    expected = (assets / 'index.html').read_bytes()
    try:
        with urlopen(url, timeout=1) as response:
            return response.read(len(expected) + 1) == expected
    except OSError:
        return False


if __name__ == '__main__':
    raise SystemExit(main())
