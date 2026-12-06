"""Open the retained Figma Make build without loading the product or its data."""
import argparse
import errno
import functools
import hashlib
import http.client
import http.server
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_DIST = ROOT / 'artifacts/reference-sources/figma-make-20261009/export/dist'


def default_directory(root=ROOT):
    bilingual = root / 'output/prototype-bilingual/dist'
    return bilingual if (bilingual / 'index.html').is_file() else root / 'artifacts/reference-sources/figma-make-20261009/export/dist'


class PreviewHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, directory, signature, **kwargs):
        self.preview_root = Path(directory)
        self.signature = signature
        super().__init__(*args, directory=str(directory), **kwargs)

    def send_head(self):
        target = (self.preview_root / unquote(urlsplit(self.path).path).lstrip('/')).resolve()
        if not target.is_relative_to(self.preview_root):
            self.send_error(404)
            return None
        if target.is_dir():
            target = target / 'index.html'
        if not target.is_file() or not target.resolve().is_relative_to(self.preview_root):
            self.send_error(404)
            return None
        return super().send_head()

    def end_headers(self):
        self.send_header('X-Orbisarium-Prototype', self.signature)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def log_message(self, _format, *args):
        pass


def matching_preview(port, signature):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=0.5)
    try:
        connection.request('GET', '/')
        response = connection.getresponse()
        return (response.status == 200
                and response.getheader('X-Orbisarium-Prototype') == signature
                and hashlib.sha256(response.read(2_000_000)).hexdigest() == signature)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def prepare_server(directory, port):
    directory = Path(directory).expanduser().resolve()
    index = directory / 'index.html'
    if not index.is_file() or not index.resolve().is_relative_to(directory):
        raise ValueError(f'Built prototype index.html is missing: {index}. '
                         'Build prototypes/make-bilingual, or use --directory with '
                         'the recovered build. See the reference book section 13.3.3.')
    signature = hashlib.sha256(index.read_bytes()).hexdigest()
    handler = functools.partial(PreviewHandler, directory=directory, signature=signature)
    try:
        server = http.server.ThreadingHTTPServer(('127.0.0.1', port), handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE or port == 0:
            raise
        if matching_preview(port, signature):
            return None, f'http://127.0.0.1:{port}/'
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    return server, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--directory', type=Path, help='Built prototype dist directory')
    source.add_argument('--original', action='store_true', help='Use the unchanged historical Make build')
    parser.add_argument('--port', type=int, default=5176, help='Preferred local port; occupied ports are not stopped')
    parser.add_argument('--no-browser', action='store_true', help='Print the URL without opening a browser')
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    try:
        directory = args.directory or (ORIGINAL_DIST if args.original else default_directory())
        server, reused = prepare_server(directory, args.port)
    except (OSError, ValueError) as exc:
        print(f'Prototype preview: {exc}', file=sys.stderr)
        return 1
    url = reused or f'http://127.0.0.1:{server.server_port}/'
    print('Orbisarium Figma Make prototype: demo data only, no research database.', flush=True)
    print(f'{url}  (already running)' if reused else url, flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    if reused:
        return 0
    print('Keep this terminal open. Press Ctrl+C to stop this preview.', flush=True)
    try:
        with server:
            server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print('\nPrototype preview stopped.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
