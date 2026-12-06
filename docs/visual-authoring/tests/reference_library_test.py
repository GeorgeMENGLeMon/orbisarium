import hashlib
import json
from pathlib import Path
import runpy
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


class ReferenceLibraryTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((EX / "reference-library.json").read_text())
        self.works = {w["id"]: w for w in self.data["works"]}

    def test_reproducible_index(self):
        renderer = runpy.run_path(str(EX / "build_reference_library.py"))
        self.assertEqual(renderer["render"]() + "\n", (EX / "index.html").read_text())

    def test_scenarios_and_provenance(self):
        groups = self.data["collections"]
        self.assertEqual([len(g["scenes"]) for g in groups], [8, 7, 5, 7])
        self.assertEqual(len(self.works), len(self.data["works"]))
        used = set()
        for g in groups:
            for s in g["scenes"]:
                self.assertTrue(s["question"] and s["guidance"])
                self.assertTrue(s["works"] and all(w in self.works for w in s["works"]))
                used.update(s["works"])
        self.assertEqual(used, set(self.works))
        for w in self.works.values():
            self.assertTrue(w["by"] and w["kind"] and w["state"])
            for url in [w["url"], *(item["url"] for item in w["more"])]:
                target = urlsplit(url)
                if not target.scheme:
                    self.assertTrue((EX / target.path).is_file(), url)
        self.assertNotEqual(self.works["cachesmith"]["kind"], self.works["cs-decision"]["kind"])
        self.assertNotIn("print-fixture", self.data["featured"])

    def test_bundled_media_credit_and_bytes(self):
        credits = json.loads((EX / "reference-media/credits.json").read_text())["local"]
        self.assertEqual({c["file"] for c in credits}, {w["image"] for w in self.works.values() if "image" in w})
        for c in credits:
            self.assertTrue(c["source"] and c["rights"] and c["change"])
            self.assertEqual(hashlib.sha256((EX/"reference-media"/c["file"]).read_bytes()).hexdigest(), c["sha256"])
