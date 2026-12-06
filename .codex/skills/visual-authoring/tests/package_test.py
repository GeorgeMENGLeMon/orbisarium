import unittest,tempfile,shutil,importlib.util,json,zipfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('portable_package',ROOT/'scripts/package.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class PackageTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.root=self.base/'source';shutil.copytree(ROOT,self.root,ignore=shutil.ignore_patterns('__pycache__'))
 def tearDown(self):self.tmp.cleanup()
 def test_export_manifest_matches_every_extracted_file(self):
  out=self.base/'bundle.zip';mod.build(self.root,out)
  with zipfile.ZipFile(out) as z:
   manifest=json.loads(z.read('visual-authoring/manifest.json'))
   for name,meta in manifest['files'].items():self.assertEqual(hashlib.sha256(z.read('visual-authoring/'+name)).hexdigest(),meta['sha256'])
   self.assertNotIn('source/',manifest['files']);self.assertEqual(manifest['entry'],'SKILL.md')
 def test_modified_icon_is_rejected(self):
  f=next((self.root/'assets/icons').glob('*.svg'));f.write_text(f.read_text()+' ')
  with self.assertRaisesRegex(ValueError,'Icon hash mismatch'):mod.build(self.root,self.base/'bad.zip')
 def test_external_symlink_is_rejected(self):
  (self.root/'assets/escape').symlink_to(self.base)
  with self.assertRaisesRegex(ValueError,'symlinks'):mod.build(self.root,self.base/'bad.zip')
 def test_unrelated_output_is_never_overwritten(self):
  f=self.base/'important.md';f.write_text('retain me')
  with self.assertRaises(ValueError):mod.build(self.root,f)
  self.assertEqual(f.read_text(),'retain me')
 def test_broken_relative_reference_is_rejected(self):
  f=self.root/'README.md';f.write_text(f.read_text()+'\n[missing](references/absent.md)\n')
  with self.assertRaisesRegex(ValueError,'Broken or escaping'):mod.build(self.root,self.base/'bad.zip')
 def test_current_manifest_check_is_read_only(self):
  mod.build(self.root,self.base/'bundle.zip')
  before=(self.root/'manifest.json').read_bytes()
  self.assertTrue(mod.check(self.root)['current'])
  self.assertEqual((self.root/'manifest.json').read_bytes(),before)
 def test_changed_added_and_removed_files_make_manifest_stale(self):
  mod.build(self.root,self.base/'bundle.zip')
  manifest_before=(self.root/'manifest.json').read_bytes()
  f=self.root/'README.md';f.write_text(f.read_text()+'\nNew confirmed preference.\n')
  (self.root/'references/new.md').write_text('New reference')
  (self.root/'references/evolution.md').unlink()
  state=mod.check(self.root)
  self.assertFalse(state['current']);self.assertIn('README.md',state['changed'])
  self.assertIn('references/new.md',state['added']);self.assertIn('references/evolution.md',state['removed'])
  self.assertEqual((self.root/'manifest.json').read_bytes(),manifest_before)
 def test_version_drift_is_reported(self):
  mod.build(self.root,self.base/'bundle.zip')
  p=self.root/'manifest.json';d=json.loads(p.read_text());d['version']='0.0.0';p.write_text(json.dumps(d))
  state=mod.check(self.root);self.assertFalse(state['current']);self.assertTrue(state['versionMismatch'])
 def test_export_rejects_untranslated_english_change(self):
  f=self.root/'references/technical.md';f.write_text(f.read_text()+'\nNew mechanism constraint.\n')
  with self.assertRaisesRegex(ValueError,'out of sync'):mod.build(self.root,self.base/'stale.zip')
  self.assertFalse((self.base/'stale.zip').exists())
if __name__=='__main__':unittest.main()
