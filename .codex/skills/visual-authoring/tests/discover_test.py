import runpy
import unittest
from pathlib import Path

entries = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/discover.py'))['entries']


class FeedTests(unittest.TestCase):
    def test_atom_uses_alternate_not_self(self):
        feed = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Film</title><link rel="self" href="https://example.org/api"/><link href="https://example.org/film"/></entry></feed>'
        self.assertEqual(entries(feed), [{'title': 'Film', 'url': 'https://example.org/film'}])

    def test_rss_deduplicates(self):
        item = '<item><title>Essay</title><link>https://example.org/essay</link></item>'
        self.assertEqual(len(entries(('<rss><channel>'+item*2+'</channel></rss>').encode())), 1)

    def test_unreadable_or_empty_is_not_no_updates(self):
        for body in [b'<html/>', b'<rss><channel/></rss>']:
            with self.assertRaises(ValueError):
                entries(body)
