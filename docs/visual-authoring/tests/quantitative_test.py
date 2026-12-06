import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


class QuantitativeExampleTests(unittest.TestCase):
    def test_rebuild_after_editing_one_trace_and_unit(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp)
            for directory in ('assets', 'examples'):
                shutil.copytree(root / directory, copy / directory)
            examples = copy / 'examples'
            source = examples / 'cases.json'
            config = json.loads(source.read_text())
            case = next(c for c in config['cases'] if c['id'] == 'quantitative')
            # Move the case and change the winning request, its slowest stage and the unit.
            config['cases'].remove(case)
            config['cases'].append(case)
            case['data']['requests'][0]['times'] = [20, 5, 3]
            case['data']['unit'] = 's'
            source.write_text(json.dumps(config))
            subprocess.run([sys.executable, examples / 'build_examples.py'], check=True,
                           capture_output=True)
            svg = ET.parse(examples / case['file'])
            labels = [el.text for el in svg.iter('{http://www.w3.org/2000/svg}tspan')]
            for expected in ('Total duration (s)', 'Time per stage (s)', '28'):
                self.assertIn(expected, labels)
            gallery = (examples / 'fixtures.html').read_text()
            embedded = json.loads(re.search(r'^const cases=(.+);$', gallery, re.M)[1])
            updated = next(c for c in embedded if c['id'] == 'quantitative')
            self.assertEqual(updated['answer'], '请求 A 共 28 s，其中 Read 用时最长（20 s）。')
