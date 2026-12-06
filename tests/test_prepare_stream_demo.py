import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "prepare_stream_demo", Path(__file__).resolve().parents[1] / "scripts/prepare_stream_demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class SourceTests(unittest.TestCase):
    def test_sections_use_real_headings_and_keep_intro_and_fenced_code(self):
        body = "Opening.\n\n## First\n\n```text\n## Literal\n```\n\n### Last\n\nEnd."
        self.assertEqual(demo.sections(body), [
            {"heading": "", "body": "Opening."},
            {"heading": "First", "body": "```text\n## Literal\n```"},
            {"heading": "Last", "body": "End."}])

    def test_rich_body_has_no_live_html(self):
        soup = demo.BeautifulSoup('<article><p>Opening <a href="javascript:bad()">word</a></p>'
            '<script>bad()</script><figure><img src="/plot.png" alt="Plot">'
            '<figcaption>Data from May</figcaption></figure><h2>Values</h2><table><tr><th>A</th>'
            '<th>B</th></tr><tr><td>10</td><td>20</td></tr></table></article>', 'html.parser')
        body = demo.markdown(soup.article, "https://example.org/post")
        for part in ["Opening word", "Data from May", "https://example.org/plot.png", "## Values", "10", "20"]:
            self.assertIn(part, body)
        for part in ["bad()", "<script", "javascript:"]:
            self.assertNotIn(part, body)

    def test_access_shell_is_not_an_article(self):
        with self.assertRaises(ValueError):
            demo.extract("azure", b"<html><body>Sign in</body></html>")

    @unittest.skipUnless((demo.ROOT / demo.MARKER).is_file(), "requires the local captured originals")
    def test_publisher_material_survives_in_exact_reader_version(self):
        from markdown_it import MarkdownIt

        originals = demo.captures(True)
        saved = json.loads((demo.ROOT / demo.MARKER).read_text())
        store = demo.WorkbenchStore(demo.ROOT)
        self.assertEqual(len(saved["sources"]), 5)
        for item in saved["sources"]:
            key = item["key"]
            self.assertEqual(item, demo.manifest_item(store, key, item["eventId"], originals[key]))
        paper = originals["paper"]
        html = demo.BeautifulSoup(paper.payload, "html.parser", from_encoding="utf-8")
        self.assertEqual(len(html.select("article math")), 158)
        for formula in html.select("article math annotation"):
            self.assertIn(formula.get_text(), paper.body)
        for obj in html.select("article object[type='image/svg+xml']"):
            self.assertIn(demo.urljoin(paper.url, obj["data"]), paper.body)
        parser = MarkdownIt().enable("table")
        for key, count in [("azure", 2), ("paper", 6)]:
            self.assertEqual(sum(t.type == "table_open" for t in parser.parse(originals[key].body)), count)
        self.assertIn("Not recovered: investigate", originals["openai"].body)
        self.assertIn("https://arxiv.org/abs/2609.20820", originals["mit"].links)
        self.assertEqual(next(i["versionLabel"] for i in saved["sources"] if i["key"] == "paper"),
                         "v3 · 修订于 2026-09-30")
