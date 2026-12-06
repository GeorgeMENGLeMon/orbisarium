"""Local static preview checks; no product database or external requests."""
import contextlib
import http.client
import importlib.util
import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/preview_prototype.py'


class PrototypePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assertion = unittest.TestCase()
        cls.assertion.assertTrue(SCRIPT.is_file(), 'The local prototype launcher is missing')
        spec = importlib.util.spec_from_file_location('prototype_preview', SCRIPT)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dist = self.root / 'dist'
        self.dist.mkdir()
        (self.dist / 'index.html').write_text('<!doctype html><title>Prototype only</title>')
        (self.root / 'private.txt').write_text('must not be served')

    def server(self, port=0):
        server, reused = self.module.prepare_server(self.dist, port)
        self.assertIsNotNone(server)
        self.assertFalse(reused)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        return server

    def request(self, server, path):
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
        try:
            conn.request('GET', path)
            response = conn.getresponse()
            return response.status, response.read(), response.getheader('X-Orbisarium-Prototype')
        finally:
            conn.close()

    def test_missing_build_fails_without_creating_workspace(self):
        with self.assertRaisesRegex(ValueError, 'index.html'):
            self.module.prepare_server(self.root / 'missing', 0)
        self.assertFalse((self.root / 'missing').exists())

    def test_default_prefers_bilingual_build_and_keeps_original_fallback(self):
        original = self.root / 'artifacts/reference-sources/figma-make-20261009/export/dist'
        bilingual = self.root / 'output/prototype-bilingual/dist'
        self.assertEqual(self.module.default_directory(self.root), original)
        bilingual.mkdir(parents=True)
        self.assertEqual(self.module.default_directory(self.root), original)
        (bilingual / 'index.html').write_text('bilingual build')
        self.assertEqual(self.module.default_directory(self.root), bilingual)

    def test_loopback_server_serves_built_assets_only(self):
        server = self.server()
        self.assertEqual(server.server_address[0], '127.0.0.1')
        status, content, signature = self.request(server, '/')
        self.assertEqual(status, 200)
        self.assertEqual(content, (self.dist / 'index.html').read_bytes())
        self.assertTrue(signature)
        for path in ['/../private.txt', '/%2e%2e/private.txt', '/missing']:
            self.assertEqual(self.request(server, path)[0], 404)

    def test_symlinks_and_directory_listing_are_not_exposed(self):
        (self.dist / 'leak').symlink_to(self.root / 'private.txt')
        (self.dist / 'list').mkdir()
        server = self.server()
        self.assertEqual(self.request(server, '/leak')[0], 404)
        self.assertEqual(self.request(server, '/list/')[0], 404)

    def test_repeat_launch_reuses_matching_preview(self):
        server = self.server()
        reused_server, url = self.module.prepare_server(self.dist, server.server_port)
        self.assertIsNone(reused_server)
        self.assertEqual(url, f'http://127.0.0.1:{server.server_port}/')

    def test_other_service_on_preferred_port_is_left_alone(self):
        with contextlib.closing(socket.socket()) as occupied:
            occupied.bind(('127.0.0.1', 0))
            occupied.listen(1)
            port = occupied.getsockname()[1]
            server = self.server(port)
            self.assertNotEqual(server.server_port, port)
            self.assertEqual(occupied.getsockname()[1], port)

    def test_no_browser_option_does_not_launch_browser(self):
        existing = self.server()
        with patch.object(self.module.webbrowser, 'open') as browser:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                result = self.module.main(['--directory', str(self.dist), '--port', str(existing.server_port), '--no-browser'])
            self.assertEqual(result, 0)
            browser.assert_not_called()
            self.assertIn('already running', output.getvalue())


if __name__ == '__main__':
    unittest.main()
