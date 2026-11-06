"""Reference-book integrity only; no application, database or network execution."""
import hashlib
import json
import re
import struct
import subprocess
import sys
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BOOK = ROOT / 'docs/context/getinformation-chat-handoff.md'
BASE = '3f3b4c9cb5074e695cea3bf3e25b3518e71d04e6'


def prior(path):
    return subprocess.check_output(['git', 'show', f'{BASE}:{path}'], cwd=ROOT).decode()


class ReferenceBookTests(unittest.TestCase):
    def setUp(self):
        self.book = BOOK.read_text()
        self.old = prior('docs/context/getinformation-chat-handoff.md')

    def test_reference_book_identity_and_current_snapshot(self):
        self.assertTrue(self.book.startswith('# Orbisarium 项目参考书\n'))
        self.assertIn('<!-- book:current-state:start -->', self.book)
        self.assertIn('--collection', self.book)
        self.assertIn('### 2.3 贯穿全书的三个使用案例', self.book)

    def test_protected_vision_and_research_behavior_unchanged(self):
        for start, end in [('<a id="vision-narrative"></a>', '<a id="architecture-chat-record"></a>'),
                           ('### 1.4 更新后的完整愿景', '<a id="vision-narrative"></a>'),
                           ('### 11.5 将主动研究落实为可检查的行为', '<a id="safety"></a>')]:
            segment = self.old[self.old.index(start):self.old.index(end)]
            self.assertTrue(segment.rstrip() in self.book, f'Protected passage changed: {start}')

    def test_all_original_requirements_and_mermaid_preserved(self):
        old_main = self.old.split('## 历史附录：原始交接')[0]
        for row in re.findall(r'^\| GI-[FN]\d{2} \|.*$', old_main, re.M):
            self.assertIn(row, self.book)
        for diagram in re.findall(r'```mermaid\n.*?\n```', old_main, re.S):
            self.assertTrue(diagram in self.book, 'Original Mermaid diagram changed')

    def test_architecture_source_present_and_unchanged_except_local_links(self):
        record = ROOT / 'docs/context/records/2026-11-06-world-intelligence-architecture'
        source = (record / 'README.md').read_text().split('<!-- preserved-source-body:start -->')[1].split('<!-- preserved-source-body:end -->')[0].strip()
        for target in ['source.txt', 'core-data-relations.mmd', 'assets/core-data-relations.png']:
            source = source.replace(f']({target})', f'](records/2026-11-06-world-intelligence-architecture/{target})')
        self.assertTrue(source in self.book, 'Full protected architecture source is absent or changed')
        self.assertEqual(hashlib.sha256((record / 'source.txt').read_bytes()).hexdigest(),
                         'd3e460ae02af9c42e7f88d59eec72dd1c34ba40b4f8a2049d6d6e233bdfcc385')

    def test_original_history_preserved_outside_current_book(self):
        history = self.old[self.old.index('## 历史附录：原始交接'):]
        self.assertTrue((BOOK.parent / 'getinformation-original-handoff.md').read_text().endswith(history))
        self.assertNotIn('# GetInformation — Current Chat Handoff', self.book)
        for source, target in [('current-progress.md', 'getinformation-progress-history.md'),
                               ('getinformation-system-map.md', 'getinformation-system-map-history.md')]:
            self.assertTrue((BOOK.parent / target).read_text().endswith(prior('docs/context/' + source)))

    def test_short_views_are_generated_from_book(self):
        result = subprocess.run([sys.executable, 'scripts/sync_reference_book.py', '--check'],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_existing_explicit_anchors_remain_resolvable(self):
        old_current = self.old.split('## 历史附录：原始交接')[0]
        self.assertTrue(set(re.findall(r'<a id="([^"]+)"', old_current)) <=
                        set(re.findall(r'<a id="([^"]+)"', self.book)))

    def test_legacy_inbound_map_link_retained(self):
        anchor = '6-下一步按能验收的闭环推进'
        self.assertIn(f'id="{anchor}"', (BOOK.parent / 'getinformation-system-map.md').read_text())
        self.assertRegex((BOOK.parent / 'getinformation-system-map-history.md').read_text(),
                         r'(?m)^## 6\. 下一步：按能验收的闭环推进$')

    def test_portable_figure_exports_and_editable_source(self):
        folder = BOOK.parent / 'figures/reference-book'
        data = json.loads((folder / 'figures.json').read_text())
        self.assertEqual(len(data['figures']), 3)
        self.assertTrue((folder / data['iconLicense']).is_file())
        for figure in data['figures']:
            svg = (folder / f"{figure['id']}.svg").read_text()
            tree = ET.fromstring(svg)
            self.assertEqual(tree.attrib['viewBox'], f"0 0 {figure['width']} {figure['height']}")
            self.assertNotRegex(svg, r'<(?:image|foreignObject|script)\b')
            self.assertTrue(figure['title'] in svg)
            png = (folder / f"{figure['id']}.png").read_bytes()
            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(struct.unpack('>II', png[16:24]), (figure['width']*2, figure['height']*2))

    def test_generated_svg_matches_source(self):
        result = subprocess.run(['node', 'scripts/export_reference_figures.cjs', '--check'],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
