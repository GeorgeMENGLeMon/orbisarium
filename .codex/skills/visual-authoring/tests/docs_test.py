import unittest,tempfile,shutil,importlib.util
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('docs_sync',ROOT/'scripts/docs.py')
class DocumentationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'source'
  shutil.copytree(ROOT,self.root,ignore=shutil.ignore_patterns('__pycache__'))
  self.mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.mod)
 def tearDown(self):self.tmp.cleanup()
 def test_english_change_requires_chinese_review_without_changing_files(self):
  self.mod.stamp(self.root)
  path=self.root/'references/composition.md';path.write_text(path.read_text()+'\nNew condition requiring a Chinese revision.\n')
  guide=self.root/self.mod.GUIDE;before=guide.read_bytes()
  result=self.mod.check(self.root)
  self.assertFalse(result['current']);self.assertIn('references/composition.md',result['stale'])
  self.assertEqual(guide.read_bytes(),before)
 def test_every_primary_english_document_has_one_translation_section(self):
  self.mod.stamp(self.root)
  path=self.root/'references/new-topic.md';path.write_text('# New specialist rules\n')
  result=self.mod.check(self.root)
  self.assertFalse(result['current']);self.assertIn('references/new-topic.md',result['missing'])
 def test_review_stamp_preserves_both_languages_prose(self):
  guide=self.root/self.mod.GUIDE;before=guide.read_text()
  primary={p:p.read_bytes() for p in [self.root/'SKILL.md',self.root/'README.md',*sorted((self.root/'references').glob('*.md'))]}
  self.mod.stamp(self.root)
  self.assertTrue(self.mod.check(self.root)['current'])
  self.assertEqual(self.mod.strip_stamps(guide.read_text()),self.mod.strip_stamps(before))
  self.assertTrue(all(p.read_bytes()==b for p,b in primary.items()))
 def test_existing_file_with_wrong_topic_link_cannot_be_stamped(self):
  guide=self.root/self.mod.GUIDE
  guide.write_text(guide.read_text().replace('references/composition.md#typography)', 'references/composition.md#overview-and-detail)'))
  self.assertIn('references/composition.md',self.mod.check(self.root)['sectionLinkErrors'])
  with self.assertRaisesRegex(ValueError,'section pair'):self.mod.stamp(self.root)
 def test_duplicate_and_empty_translations_are_rejected(self):
  guide=self.root/self.mod.GUIDE
  guide.write_text(guide.read_text()+'\n<!-- translation-source: README.md sha256=pending -->\n<!-- /translation-source -->\n')
  with self.assertRaisesRegex(ValueError,'Duplicate|empty'):self.mod.stamp(self.root)
if __name__=='__main__':unittest.main()
