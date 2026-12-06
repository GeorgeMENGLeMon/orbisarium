#!/usr/bin/env python3
"""Build a self-contained, explicitly bounded local skill archive. No uploads."""
from pathlib import Path
import argparse,hashlib,json,re,zipfile,tempfile,os,runpy
ROOT=Path(__file__).resolve().parents[1]
VERSION='0.2.20'
TOP={'SKILL.md','README.md','Visual_Authoring.zh-CN.md'}
DIRS={'agents','references','assets','examples','scripts','tests'}
def sha(data):return hashlib.sha256(data).hexdigest()
def documentation(root):return runpy.run_path(str(root/'scripts/docs.py'))['check'](root)
def check(root):
 """Read-only freshness check; content equality is not semantic acceptance."""
 files=selected(root)
 actual={p.relative_to(root).as_posix():{'sha256':sha(p.read_bytes()),'bytes':p.stat().st_size} for p in files}
 try:
  manifest=json.loads((root/'manifest.json').read_text())
  expected=manifest['files']
  if not isinstance(expected,dict):raise ValueError('Invalid files mapping')
 except (OSError,ValueError,KeyError,TypeError) as error:
  return {'current':False,'reason':'Manifest missing or invalid: '+str(error)}
 added=sorted(actual.keys()-expected.keys());removed=sorted(expected.keys()-actual.keys())
 changed=sorted(name for name in actual.keys()&expected.keys() if actual[name]!=expected[name])
 mismatch=manifest.get('version')!=VERSION
 package_mismatch=manifest.get('package')!='visual-authoring'
 docs=documentation(root)
 return {'current':not(added or removed or changed or mismatch or package_mismatch) and docs['current'],'version':VERSION,'manifestVersion':manifest.get('version'),'versionMismatch':mismatch,'packageMismatch':package_mismatch,'added':added,'removed':removed,'changed':changed,'documentation':docs}
def selected(root):
 files=[]
 for p in sorted(root.rglob('*')):
  rel=p.relative_to(root)
  if p.is_symlink():raise ValueError('Package must not depend on symlinks: '+str(rel))
  if not p.is_file() or any(s.startswith('.') or s=='__pycache__' for s in rel.parts):continue
  if len(rel.parts)==1 and rel.name not in TOP:continue
  if len(rel.parts)>1 and rel.parts[0] not in DIRS:continue
  if p.suffix.lower() in {'.zip','.tar','.gz','.pyc','.woff','.woff2','.ttf','.otf'}:raise ValueError('Unexpected archive, cache or font: '+str(rel))
  files.append(p)
 return files
def verify(root,files):
 names={p.relative_to(root).as_posix() for p in files}
 for p in files:
  if p.suffix in {'.md','.json','.html','.py','.mjs','.yaml','.svg'}:
   text=p.read_text()
   if re.search(r'/(?:Users|home)/[A-Za-z0-9_.-]+/|localhost:\d|127\.0\.0\.1:\d',text):raise ValueError('Machine-bound locator in '+str(p.relative_to(root)))
  if p.suffix=='.md':
   for link in re.findall(r'(?<!!)\[[^\]]*\]\(([^)]+)\)',p.read_text()):
    if '://' in link or link.startswith('#'):continue
    target=(p.parent/link.split('#')[0]).resolve()
    if not target.is_relative_to(root.resolve()) or not target.exists():raise ValueError('Broken or escaping reference: '+link+' in '+str(p))
 for icon in json.loads((root/'assets/icons/manifest.json').read_text())['icons']:
  f=root/'assets/icons'/icon['file']
  if sha(f.read_bytes())!=icon['sha256']:raise ValueError('Icon hash mismatch: '+icon['file'])
  if not (f.parent/icon['licenseFile']).is_file():raise ValueError('Missing license: '+icon['file'])
 docs=documentation(root)
 if not docs['current']:raise ValueError('Chinese reading edition is out of sync: '+json.dumps(docs))
 return names
def build(root,out):
 out=out.resolve()
 if out.suffix.lower()!='.zip':raise ValueError('Export destination must be a .zip file')
 if out.is_relative_to(root.resolve()):raise ValueError('Export destination must be outside the canonical package')
 if out.exists():
  try:
   with zipfile.ZipFile(out) as existing:
    if json.loads(existing.read('visual-authoring/manifest.json')).get('package')!='visual-authoring':raise ValueError('Unrelated archive')
  except (OSError,zipfile.BadZipFile,KeyError,ValueError) as e:raise ValueError('Refusing to overwrite unrelated output') from e
 files=selected(root);names=verify(root,files)
 manifest={'package':'visual-authoring','version':VERSION,'status':'experimental','entry':'SKILL.md','documentation':{'primaryLanguage':'en','chineseReadingEdition':'Visual_Authoring.zh-CN.md','synchronization':'Reviewed source hashes; export rejects stale translation sections'},'scope':'Local portable workflow; no private sources, proprietary fonts or installed-plugin runtime required for reading.','palettePolicy':'Derived snapshots, not a second source catalog; see asset provenance.','files':{p.relative_to(root).as_posix():{'sha256':sha(p.read_bytes()),'bytes':p.stat().st_size} for p in files}}
 manifest_text=json.dumps(manifest,ensure_ascii=False,indent=2)+'\n'
 (root/'manifest.json').write_text(manifest_text)
 out.parent.mkdir(parents=True,exist_ok=True)
 handle,temp=tempfile.mkstemp(prefix='.visual-authoring-',suffix='.zip',dir=out.parent);os.close(handle)
 try:
  with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
   for p in files:z.writestr('visual-authoring/'+p.relative_to(root).as_posix(),p.read_bytes())
   z.writestr('visual-authoring/manifest.json',manifest_text)
  with zipfile.ZipFile(temp) as z:
   assert z.testzip() is None
   for name,meta in manifest['files'].items():assert sha(z.read('visual-authoring/'+name))==meta['sha256']
  os.replace(temp,out)
 finally:
  if os.path.exists(temp):os.unlink(temp)
 return {'archive':str(out),'version':VERSION,'files':len(names)+1,'bytes':out.stat().st_size,'sha256':sha(out.read_bytes())}
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--out',type=Path);mode.add_argument('--check',action='store_true');a=p.parse_args()
 result=check(ROOT) if a.check else build(ROOT,a.out)
 print(json.dumps(result,ensure_ascii=False,indent=2))
 if a.check and not result['current']:raise SystemExit(1)
