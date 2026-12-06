#!/usr/bin/env python3
"""Check Chinese reading coverage against English originals; never auto-translate."""
from pathlib import Path
import argparse,hashlib,json,re
ROOT=Path(__file__).resolve().parents[1]
GUIDE='Visual_Authoring.zh-CN.md'
START=re.compile(r'<!-- translation-source: ([^\s]+) sha256=([^\s]+) -->')
BLOCK=re.compile(r'<!-- translation-source: ([^\s]+) sha256=([^\s]+) -->(.*?)<!-- /translation-source -->',re.S)
def strip_stamps(text):
 return START.sub(lambda m:f'<!-- translation-source: {m[1]} sha256=REVIEWED -->',text)
def sources(root):
 return ['README.md','SKILL.md',*[p.relative_to(root).as_posix() for p in sorted((root/'references').glob('*.md'))]]
def section_pairs_valid(root, source, translation):
 """Each English H2 links to its Chinese H3 and receives a link back."""
 english=re.findall(r'^## (.+)$',(root/source).read_text(),re.M)
 chinese=re.findall(r'^### (.+)$',translation,re.M)
 if len(english)!=len(chinese):return False
 def slug(title):return re.sub(r'[^\w -]','',title.lower()).replace(' ','-')
 for left,right in zip(english,chinese):
  en=re.fullmatch(r'\[([^]]+)\]\(([^)]+)\)',left)
  zh=re.fullmatch(r'\[([^]]+)\]\(([^)]+)\)',right)
  if not en or not zh:return False
  guide=('../' if '/' in source else '')+GUIDE
  if en[2]!=guide+'#'+slug(zh[1]) or zh[2]!=source+'#'+slug(en[1]):return False
 return True
def inspect(root):
 text=(root/GUIDE).read_text();blocks=list(BLOCK.finditer(text));expected=sources(root)
 found=[b[1] for b in blocks]
 duplicates=sorted({p for p in found if found.count(p)>1})
 empty=[b[1] for b in blocks if not b[3].strip()]
 malformed=len(START.findall(text))!=len(blocks) or text.count('<!-- /translation-source -->')!=len(blocks)
 missing=sorted(set(expected)-set(found));unexpected=sorted(set(found)-set(expected))
 hashes={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in expected}
 stale=sorted(b[1] for b in blocks if b[1] in hashes and b[2]!=hashes[b[1]])
 result={'current':not(missing or unexpected or duplicates or empty or malformed or stale),'primaryDocuments':len(expected),'translatedSections':len(blocks),'missing':missing,'unexpected':unexpected,'duplicate':duplicates,'empty':empty,'malformed':malformed,'stale':stale,'meaningReview':'Hashes track reviewed revisions, not semantic equivalence or translation quality.'}
 errors=[b[1] for b in blocks if b[1] in hashes and not section_pairs_valid(root,b[1],b[3])]
 result['sectionLinkErrors']=errors
 result['current']=result['current'] and not errors
 return text,blocks,hashes,result
def check(root):
 try:return inspect(root)[3]
 except OSError as error:return {'current':False,'reason':'Reading document or source missing: '+str(error)}
def stamp(root):
 text,blocks,hashes,result=inspect(root)
 if result['duplicate']:raise ValueError('Duplicate translation source sections: '+', '.join(result['duplicate']))
 if result['empty']:raise ValueError('Translation section is empty: '+', '.join(result['empty']))
 if result['missing'] or result['unexpected'] or result['malformed']:raise ValueError('Translation coverage must be complete before review stamping: '+json.dumps(result))
 if result['sectionLinkErrors']:raise ValueError('Broken bilingual section pair: '+', '.join(result['sectionLinkErrors']))
 # Only metadata changes. The caller must have translated and reviewed the prose.
 updated=START.sub(lambda m:f'<!-- translation-source: {m[1]} sha256={hashes[m[1]]} -->',text)
 (root/GUIDE).write_text(updated)
 return check(root)
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);mode=p.add_mutually_exclusive_group(required=True)
 mode.add_argument('--check',action='store_true');mode.add_argument('--stamp-reviewed',action='store_true');a=p.parse_args()
 result=stamp(ROOT) if a.stamp_reviewed else check(ROOT)
 print(json.dumps(result,ensure_ascii=False,indent=2))
 if not result['current']:raise SystemExit(1)
