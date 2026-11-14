"""Typography/export regressions; browser measurements are checked separately."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def js(script):
    return subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)


class FigureTypography(unittest.TestCase):
    def test_technical_labels_do_not_inherit_conceptual_handwriting(self):
        result = js("const x=require('./scripts/export_architecture_figures.cjs');"
                    "console.log(JSON.stringify(Object.values(x.generated().outputs).map(s=>"
                    "s.includes('data-typography=\"technical\"'))))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [True] * 4)

    def test_conceptual_figures_keep_their_own_typography(self):
        result = js("const x=require('./scripts/export_reference_figures.cjs');"
                    "console.log(x.svg(x.data.figures[0]))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('data-typography="conceptual"', result.stdout)
        self.assertIn('Chalkboard SE', result.stdout)
        self.assertNotIn('textLength=', result.stdout)

    def test_technical_style_uses_clear_type_without_shrinking_labels(self):
        result = js("const x=require('./scripts/export_architecture_figures.cjs');"
                    "console.log(Object.values(x.generated().outputs)[1])")
        self.assertEqual(result.returncode, 0, result.stderr)
        style = result.stdout.split('<style>')[1].split('</style>')[0]
        self.assertIn('font-family:Arial', style)
        self.assertNotIn('Chalkboard', style)
        self.assertIn('font-size:19px', style)
        self.assertIn('font-size:17px', style)
        self.assertNotIn('textLength=', result.stdout)

    def test_canvas_and_text_collisions_are_not_silent(self):
        result = js("const {auditMeasurements}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(auditMeasurements({nodes:[],labels:[],"
                    "texts:[{text:'clipped',outside:true}],textOverlaps:[{a:'one',b:'two'}]})))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('canvas-overflow', result.stdout)
        self.assertIn('text-overlap', result.stdout)

    def test_audit_rejects_tight_padding_even_when_text_fits(self):
        result = js("const {auditMeasurements}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(auditMeasurements({texts:[],labels:[],nodes:["
                    "{id:'long-type',right:9,top:20,bottom:20,iconGap:12,centerError:0}]})))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('node-padding', result.stdout)

    def test_audit_rejects_label_backing_and_icon_collisions(self):
        result = js("const {auditMeasurements}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(auditMeasurements({texts:[],nodes:["
                    "{id:'node',right:20,top:20,bottom:20,iconGap:2,centerError:0}],labels:["
                    "{id:'edge',left:1,right:1,top:4,bottom:4}]})))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('icon-gap', result.stdout)
        self.assertIn('label-backing', result.stdout)

    def test_audit_accepts_sufficient_clearance(self):
        result = js("const {auditMeasurements}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(auditMeasurements({texts:[],nodes:["
                    "{id:'node',right:20,top:20,bottom:20,iconGap:12,centerError:0}],labels:["
                    "{id:'edge',left:6,right:6,top:4,bottom:4}]})))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])


if __name__ == '__main__':
    unittest.main()
