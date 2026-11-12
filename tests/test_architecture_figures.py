"""Documentation-only contract checks. No data store or browser is started."""
import json
from pathlib import Path
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "docs/architecture/figures/reading"


def node(script):
    return subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)


class ArchitectureFigures(unittest.TestCase):
    def test_reproducible_exports_and_source_anchors(self):
        result = subprocess.run(["node", "scripts/export_architecture_figures.cjs", "--check"],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_source_cannot_pass(self):
        result = node("const x=require('./scripts/export_architecture_figures.cjs');"
                      "const m=structuredClone(x.model);m.sources.reader.anchors=['missing_proof_anchor'];x.validate(m)")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Changed source anchor: reader", result.stderr)

    def test_dangling_edge_cannot_pass(self):
        result = node("const x=require('./scripts/export_architecture_figures.cjs');"
                      "const m=structuredClone(x.model);m.figures[0].edges[0].to='invented_api';x.validate(m)")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Dangling edge", result.stderr)

    def test_png_cannot_silently_outlive_its_source(self):
        result = node("const fs=require('node:fs');const x=require('./scripts/export_architecture_figures.cjs');"
                      "const r=JSON.parse(fs.readFileSync('docs/architecture/figures/reading/png-exports.json'));"
                      "r.exports[0].svgSha256='old_source';x.verifyPng(r)")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Stale PNG", result.stderr)

    def test_changed_file_routes_only_to_relevant_figures(self):
        result = node("const x=require('./scripts/export_architecture_figures.cjs');"
                      "console.log(JSON.stringify(x.affected(['src/getinfo/workbench/collection.py'])))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["collection-recovery"])

    def test_no_product_data_or_script_in_svg(self):
        ns = {"s": "http://www.w3.org/2000/svg"}
        manifest = json.loads((DIR / "manifest.json").read_text())
        self.assertEqual(len(manifest["figures"]), 4)
        for figure in manifest["figures"]:
            tree = ET.fromstring((DIR / figure["svg"]).read_text())
            self.assertTrue(tree.find("s:title", ns).text)
            self.assertIsNotNone(tree.find("s:metadata", ns))
            self.assertEqual(tree.findall(".//s:script", ns), [])
            self.assertEqual(tree.findall(".//s:foreignObject", ns), [])
            self.assertEqual(tree.findall(".//s:image", ns), [])
            ids = [el.attrib["id"] for el in tree.iter() if "id" in el.attrib]
            self.assertEqual(len(ids), len(set(ids)))

    def test_document_links_and_required_captions(self):
        reference = node("const x=require('./scripts/export_architecture_figures.cjs');"
                         "console.log(x.localReference(process.cwd()+'/docs/architecture/reading-architecture.md',"
                         "'../context/getinformation-chat-handoff.md#architecture'))")
        self.assertEqual(reference.returncode, 0, reference.stderr)
        self.assertTrue(reference.stdout.strip().endswith(".md#architecture"))
        self.assertNotIn("%23", reference.stdout)
        doc = ROOT / "docs/architecture/reading-architecture.md"
        text = doc.read_text()
        for figure in json.loads((DIR / "manifest.json").read_text())["figures"]:
            self.assertIn("figures/reading/" + figure["svg"], text)
        for target in re.findall(r"\]\(([^)]+)\)", text):
            if "://" not in target and not target.startswith("#"):
                self.assertTrue((doc.parent / target.split("#")[0]).exists(), target)


if __name__ == "__main__":
    unittest.main()
