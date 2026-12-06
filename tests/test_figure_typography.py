"""Typography/export regressions; browser measurements are checked separately."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def js(script):
    return subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)


class FigureTypography(unittest.TestCase):
    def test_technical_figures_retain_their_profile_identity(self):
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

    def test_all_diagram_text_uses_requested_chalkboard_without_shrinking(self):
        result = js("const x=require('./scripts/export_architecture_figures.cjs');"
                    "console.log(Object.values(x.generated().outputs)[1])")
        self.assertEqual(result.returncode, 0, result.stderr)
        style = result.stdout.split('<style>')[1].split('</style>')[0]
        self.assertIn('text{fill:#111;font-family:"Chalkboard SE"', style)
        self.assertNotIn('font-family:Arial', style)
        self.assertIn('font-size:19px', style)
        self.assertIn('font-size:17px', style)
        self.assertNotIn('textLength=', result.stdout)

    def test_arrow_and_copy_font_checks_use_rendered_faces(self):
        result = js("const {fontFindings}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(fontFindings([{text:'version FK',class:null},"
                    "{text:'raw hash',class:'copy'}],[[{familyName:'Arial',glyphCount:10}],"
                    "[{familyName:'Chalkboard SE',glyphCount:8}]])))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            {'kind': 'rendered-font', 'text': 'version FK', 'expected': 'Chalkboard SE'}
        ])

    def test_chinese_fallback_does_not_require_chalkboard_glyphs(self):
        result = js("const {fontFindings}=require('./scripts/check_figure_typography.cjs');"
                    "console.log(JSON.stringify(fontFindings([{text:'出处与证据',class:'copy'}],"
                    "[[{familyName:'PingFang SC',glyphCount:5}]])))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])

    def test_review_defaults_to_native_single_column_fixed_glyph_png(self):
        with tempfile.TemporaryDirectory(prefix='orbi-figure-review-') as folder:
            result = js("const fs=require('node:fs');const p=" + json.dumps(folder) + ";"
                        "require('./scripts/check_figure_typography.cjs').comparison(p,process.cwd());"
                        "console.log(fs.readFileSync(p+'/review.html','utf8'))")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('id="native" name="size" type="radio" checked', result.stdout)
        self.assertNotIn('repeat(2', result.stdout)
        self.assertIn('version-evidence.png" width="1200" height="940"', result.stdout)
        self.assertIn('version-evidence.svg', result.stdout)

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
