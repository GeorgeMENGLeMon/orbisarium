#!/usr/bin/env python3
"""Small retained fixtures, not a general diagram renderer. Python standard library."""
from pathlib import Path
import json,html,xml.etree.ElementTree as ET
P=Path(__file__).resolve().parent; ROOT=P.parent
CASES=json.loads((P/'cases.json').read_text())['cases']
PALETTES=json.loads((ROOT/'assets/palettes.json').read_text())['palettes']
C=PALETTES[0]['colors']; FONT='system-ui, sans-serif'
def esc(x):return html.escape(str(x),quote=True)
class Figure:
 def __init__(self,title,height=440):
  self.h=height;self.parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}" role="img"><title>{esc(title)}</title><defs><marker id="v" markerWidth="18" markerHeight="18" refX="16" refY="9" orient="auto" markerUnits="userSpaceOnUse"><path d="M2 2 L16 9 L2 16" fill="none" stroke="#111" stroke-width="3" stroke-linecap="round"/></marker></defs><rect width="960" height="100%" fill="white"/><g font-family="{FONT}" fill="#111">']
  self.text(24,42,title,30,weight=650)
 def text(self,x,y,text,size=22,anchor='start',weight=400):
  lines=text if isinstance(text,list) else [text]
  self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">'+''.join(f'<tspan x="{x}" dy="{0 if i==0 else size*1.25}">{esc(t)}</tspan>' for i,t in enumerate(lines))+'</text>')
 def rect(self,x,y,w,h,fill='white',stroke='none',width=3,r=12):self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')
 def node(self,id,x,y,w,h,label,color,icon=None):
  self.parts.append(f'<g id="{id}" data-node="true">');self.rect(x,y,w,h,'white',color,4.8)
  lines=label if isinstance(label,list) else [label];cx=x+w/2 if not icon else x+w*.36
  self.text(cx,y+h/2-(len(lines)-1)*16+9,lines,26,'middle',600)
  if icon:self.icon(icon,x+w-70,y+(h-46)/2,46)
  self.parts.append('</g>')
 def icon(self,name,x,y,size=38):
  svg=ET.parse(ROOT/'assets/icons'/f'{name}.svg').getroot();vb=[float(v) for v in svg.get('viewBox','0 0 24 24').split()];s=size/vb[2]
  attrs=' '.join(f'{key}="{esc(svg.get(key))}"' for key in ['fill','stroke','stroke-width','stroke-linecap','stroke-linejoin'] if svg.get(key) is not None)
  self.parts.append(f'<g data-icon="{esc(name)}" transform="translate({x} {y}) scale({s})" color="#111" aria-hidden="true" {attrs}>'+''.join(ET.tostring(c,encoding='unicode') for c in svg)+'</g>')
 def edge(self,id,points,label=None,label_at=None,inline=False,bg='white'):
  d='M '+' L '.join(f'{x} {y}' for x,y in points)
  self.parts.append(f'<g id="{id}" data-edge="true"><path d="{d}" stroke="#111" fill="none" stroke-width="3" stroke-linejoin="round" marker-end="url(#v)"/></g>')
  if label:
   x,y=label_at
   if inline:
    # This label uses an explicitly sized test fixture. Destination fonts must be remeasured.
    w=140;self.parts.append(f'<g data-edge-label="{id}" data-placement="inline">');self.parts.append(f'<rect data-label-backdrop="true" x="{x-w/2}" y="{y-23}" width="{w}" height="35" fill="{bg}"/>');self.text(x,y,label,20,'middle');self.parts.append('</g>')
   else:self.text(x,y,label,20,'middle')
 def save(self,name): (P/name).write_text(''.join(self.parts)+'</g></svg>')

def figures():
 a=Figure('Grouped pipeline · one main path',450)
 for x,name,color,icon in [(24,'Input','#F3F8FC','files'),(336,'Transform','#F7F5FB','workflow'),(648,'Output','#F3F9F5','box')]:
  a.rect(x,78,288,310,color);a.icon(icon,x+18,96);a.text(x+72,124,name,26,weight=600)
 for args in [('source',42,178,180,78,'Source',C[0]),('parse',353,178,180,78,'Parse',C[1]),('validate',670,178,220,78,'Validate',C[2])]:a.node(*args)
 a.edge('source-parse',[(230,217),(345,217)],'read',(286,194));a.edge('parse-check',[(541,217),(662,217)],'check',(600,194))
 a.text(52,300,['Text / JSON','Binary / archive'],22);a.text(365,300,['Normalize / map','Preserve identity'],22)
 a.node('publish',670,305,220,62,'Publish',C[0]);a.edge('valid-publish',[(780,264),(780,295)])
 a.text(24,427,'Synthetic teaching workflow; group icons, no icon quota per small entity.',20);a.save('01-dense.svg')
 a=Figure('Actor, client and tools · request and result',410)
 a.icon('user-round',54,162,64);a.text(86,145,'User',26,'middle',600)
 a.node('client',230,146,250,130,'Client',C[1],'terminal');a.node('tools',650,146,210,130,'Tools',C[0],'hammer-wrench')
 a.edge('task',[(128,199),(220,199)],'task',(171,176));a.edge('request',[(490,187),(640,187)],'request',(565,164));a.edge('result',[(640,244),(490,244)],'result',(565,226))
 a.text(24,365,'External actor is unframed. Return and request use different anchors.',22);a.save('02-sparse.svg')
 a=Figure('Permission decision · parallel inputs and a short return',610)
 for id,x,label in [('rules',85,'Rules'),('modes',330,'Modes'),('hooks',575,'Hooks')]:a.node(id,x,86,190,62,label,C[2])
 a.text(24,72,'Policy inputs · parallel, not a call order',20)
 for x in [180,425,670]:a.parts.append(f'<path d="M{x} 156V181" fill="none" stroke="#111" stroke-width="3"/>')
 a.parts.append('<path d="M180 181H670" fill="none" stroke="#111" stroke-width="3"/>');a.edge('policy',[(425,181),(425,242)])
 a.node('decision',320,250,210,100,'Decision',C[1],'shield-policy');a.text(45,293,'Tool request',26,weight=600);a.edge('input',[(212,285),(310,285)])
 a.node('execute',740,250,170,100,['Execute','tool'],C[0]);a.edge('allow',[(540,280),(730,280)],'Allow',(635,258))
 a.text(755,422,'No execution',26,weight=600);a.edge('deny',[(540,325),(630,325),(630,414),(735,414)],'Deny',(630,375),True)
 a.icon('user-round',405,485,56);a.text(433,464,'Ask user',26,'middle',600)
 a.edge('ask',[(450,360),(450,425)],'Ask',(450,395),True)
 a.edge('answer',[(395,493),(285,493),(285,325),(310,325)],'Allow / Deny',(285,421),True)
 a.text(24,580,'Illustrative authorization logic; no operating-system sandbox claim.',22);a.save('03-decision.svg')
 quantitative(next(case for case in CASES if case['id']=='quantitative'))

def quantitative(case):
 """Read across a request from its total time to its constituent stages."""
 from math import ceil, floor, isfinite, log10
 data=case['data']
 stages=data['stages']
 requests=data['requests']
 unit=data['unit']
 if len(stages)!=3 or not requests or any(len(r['times'])!=len(stages) for r in requests):
  raise ValueError('This worked example needs three stage durations per request.')
 if any(not isfinite(t) or t<0 for r in requests for t in r['times']):
  raise ValueError('Durations must be finite and nonnegative.')
 totals=[sum(r['times']) for r in requests]
 longest=max(totals)
 peak=max(max(r['times']) for r in requests)
 findings=[]
 for r,total in zip(requests,totals,strict=True):
  if total==longest:
   slow=max(r['times'])
   names='、'.join(stage for stage,t in zip(stages,r['times'],strict=True) if t==slow)
   findings.append(f"请求 {r['id']} 共 {total:g} {unit}，其中 {names} 用时最长（{slow:g} {unit}）")
 case['answer']='；'.join(findings)+'。'
 step_target=(longest or 1)/4
 magnitude=10**floor(log10(step_target))
 step=next(factor*magnitude for factor in (1,2,2.5,5,10) if factor*magnitude>=step_target)
 ticks=max(1,ceil(longest/step))
 axis_max=ticks*step
 base=134
 span=300
 bottom=170+len(requests)*64
 a=Figure('Where does each request spend its time?',bottom+102)
 a.text(24,78,'Synthetic traces · each request passes through three consecutive stages.',20)
 a.text(24,130,'Request',21,weight=600)
 a.text(base,130,f'Total duration ({unit})',21,weight=600)
 a.text(542,130,f'Time per stage ({unit})',21,weight=600)
 for i in range(ticks+1):
  x=base+span*i/ticks
  a.parts.append(f'<path d="M{x} 166V{bottom}" stroke="#cbd5db"/>')
  a.text(x,bottom+26,f'{i*step:g}',17,'middle')
 for j,stage in enumerate(stages):
  a.text(606+124*j,163,stage,18,'middle')
 for i,(r,total) in enumerate(zip(requests,totals,strict=True)):
  y=181+i*64
  a.text(50,y+30,r['id'],25,'middle',600)
  w=span*total/axis_max
  a.rect(base,y+7,w,30,'#42779C',r=1)
  a.text(base+w+9,y+30,f'{total:g}',21,weight=600)
  a.text(524,y+30,r['id'],20,'end',600)
  for j,t in enumerate(r['times']):
   strength=t/peak if peak else 0
   fill='#'+''.join(f'{round(start+(end-start)*strength):02x}' for start,end in zip((246,249,252),(129,179,209)))
   x=548+124*j
   a.rect(x,y,116,46,fill,r=3)
   a.text(x+58,y+30,f'{t:g}',21,'middle',600)
 a.text(542,bottom+26,'Darker cells take longer.',17)
 a.text(24,bottom+78,'Each bar is the sum of the three values on its row.',20)
 a.save(case['file'])

CSS='''body{margin:0;padding:28px;color:#111;background:#fff;font:18px/1.65 system-ui,sans-serif}h1{font-size:1.7em;line-height:1.3}h2{font-size:1.35em;margin-top:2em}a{color:#175b89}button,select,input{font:inherit}button,select{padding:8px 12px;border:0;border-radius:7px;background:#edf1f4;color:#111}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #175b89;outline-offset:3px}pre{padding:18px;background:#f2f4f6;overflow:auto}code{font-family:ui-monospace,monospace}blockquote{margin:24px 0;padding-left:18px;border-left:3px solid #a5b1bc}table{border-collapse:collapse;width:100%}th,td{padding:10px 12px;text-align:left;border:1px solid #b9c1c7}.three th,.three td{border:0}.three{border-top:2px solid #111;border-bottom:2px solid #111}.three thead{border-bottom:1px solid #111}.table-scroll,.figure,.formula{overflow:auto;max-width:100%}.formula math{width:max-content;margin:16px auto}.case-label{display:flex;max-width:100%}.case-label>span{white-space:nowrap}.case-label select{min-width:0;flex:1}figure{margin:28px 0}figcaption{font-size:.94em;margin-top:10px}svg,img{vertical-align:middle}.note{font-size:.94em}input[type=checkbox]{width:20px;height:20px}label{display:inline-flex;align-items:center;gap:8px;margin-right:12px}math{font-size:1.2em}button:disabled{opacity:.45}@media(max-width:420px){body{padding:20px}th,td{padding:8px}h1{font-size:1.55em}}'''
def doc(title,body,script=''):return f'<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title><style>{CSS}</style><body>{body}'+(f'<script>{script}</script>' if script else '')+'</body></html>'
def rich():
 rows=[('A','12'),('B','18'),('C','15')];table='<thead><tr><th>样本</th><th>时长 ms</th></tr></thead><tbody>'+''.join(f'<tr><td>{a}</td><td>{b}</td></tr>' for a,b in rows)+'</tbody>'
 md='''# 同一内容，不同呈现\n\n合成教学数据帮助核对排版；不代表硬件性能。正文保持自然段落，图注和来源紧邻图形。\n\n> 原文、数据与对象身份在换样式后保持。\n\n## 可编辑公式与代码\n\n$$o_i=\\sum_j a_{ij}v_j$$\n\n```python\nvalues = [12, 18, 15]\nmean = sum(values) / len(values)\n```\n\n## 数据表\n\n| 样本 | 时长 ms |\n| --- | ---: |\n| A | 12 |\n| B | 18 |\n| C | 15 |\n\n![任务与返回](02-sparse.svg)\n\nFigure 1. 本包的合成任务往返示例；原生文字与路径可编辑。\n''';(P/'05-rich-text.md').write_text(md)
 body='<h1>同一内容，不同呈现</h1><p>合成教学数据帮助核对排版；不代表硬件性能。正文保持自然段落，图注和来源紧邻图形。</p><blockquote>原文、数据与对象身份在换样式后保持。</blockquote><h2>可编辑公式与代码</h2><math display="block"><msub><mi>o</mi><mi>i</mi></msub><mo>=</mo><munder><mo>∑</mo><mi>j</mi></munder><msub><mi>a</mi><mi>ij</mi></msub><msub><mi>v</mi><mi>j</mi></msub></math><pre><code>values = [12, 18, 15]\nmean = sum(values) / len(values)</code></pre><h2>同一表格的两种样式</h2><label>表格外观 <select id="style"><option value="">网格表</option><option value="three">三线表</option></select></label><div class="table-scroll"><table id="table">'+table+'</table></div><figure><div class="figure"><img src="02-sparse.svg" width="960" alt="User向Client发任务，Client请求Tools并接收返回结果"></div><figcaption>Figure 1. 本包的合成任务往返示例；原生文字与路径可编辑。<a href="05-rich-text.md">Markdown原稿</a></figcaption></figure>'
 (P/'05-rich-text.html').write_text(doc('原生富文本',body,"document.querySelector('#style').onchange=e=>document.querySelector('#table').className=e.target.value"))
def interactive():
 from math import exp, sqrt
 data=next(case['data'] for case in CASES if case['id']=='interactive')
 queries,keys,values=data['Q'],data['K'],data['V']
 def vector(items): return '('+', '.join(map(str,items))+')'
 def decimal(items): return vector([f'{value:.3f}' for value in items])
 def row(index,masked):
  scores=[sum(a*b for a,b in zip(queries[index],key,strict=True))/sqrt(data['dk']) for key in keys]
  allowed=[not masked or j<=index for j in range(len(keys))]
  top=max(score for score,keep in zip(scores,allowed) if keep)
  factors=[exp(score-top) if keep else 0 for score,keep in zip(scores,allowed)]
  total=sum(factors)
  weights=[f/total for f in factors]
  output=[sum(w*v for w,v in zip(weights,column,strict=True)) for column in zip(*values,strict=True)]
  return {'scores':scores,'allowed':allowed,'weights':weights,'output':output}
 modes={name:[row(i,masked) for i in range(len(queries))] for name,masked in [('causal',True),('full',False)]}
 def table(result):
  rows=[]
  for j,v in enumerate(values):
   score=f"{result['scores'][j]:.3f}" if result['allowed'][j] else 'masked'
   rows.append(f"<tr><td>Key {j+1}</td><td>{score}</td><td>{result['weights'][j]:.3f}</td><td>{vector(v)}</td></tr>")
  return ''.join(rows)
 initial,last=modes['causal'][0],modes['causal'][-1]
 matrices='，'.join(f'{key} = [{", ".join(vector(v) for v in data[key])}]' for key in ('Q','K','V'))
 choices=''.join(f'<option value="{i}">{i+1}</option>' for i in range(len(queries)))
 body=f'''<h1>一行 Attention 怎样变化</h1><p>合成数学例子。{matrices}，dₖ = {data['dk']}。</p>
 <div class="attention-controls"><label>Query <select id="query">{choices}</select></label>
 <label><input id="mask" type="checkbox" checked>因果遮罩</label><button id="next">下一行</button> <button id="reset">复位</button></div>
 <noscript><style>.attention-controls{{display:none}}</style><p>当前显示 Query 1，已启用因果遮罩。</p></noscript>
 <div class="formula"><math display="block"><mi>A</mi><mo>=</mo><msub><mi>softmax</mi><mi>row</mi></msub><mo>(</mo><mfrac><mrow><mi>Q</mi><msup><mi>K</mi><mi>T</mi></msup></mrow><msqrt><mn>{data['dk']}</mn></msqrt></mfrac><mo>+</mo><mi>M</mi><mo>)</mo></math><math display="block"><mi>O</mi><mo>=</mo><mi>A</mi><mi>V</mi></math></div>
 <div class="table-scroll"><table><thead><tr><th>Key</th><th>score</th><th>weight</th><th>Value</th></tr></thead><tbody id="rows">{table(initial)}</tbody></table></div>
 <p id="output" aria-live="polite">O1 = {decimal(initial['output'])}</p>
 <details><summary>逐行核对</summary><p>启用因果遮罩时，第 i 行只读取位置不超过 i 的 Key。Query 1 只读取 Key 1，输出等于 V 的第一行。Query {len(queries)} 的权重约为 {decimal(last['weights'])}，输出约为 {decimal(last['output'])}。只在显示时舍入。</p></details>'''
 for mode in modes.values():
  for result in mode:
   result['html']=table(result)
   result['display']=decimal(result['output'])
 script='const modes='+json.dumps(modes)+';'+'''
 const query=document.querySelector('#query'), mask=document.querySelector('#mask');
 const next=document.querySelector('#next'), reset=document.querySelector('#reset');
 function render(){
   const i=Number(query.value);
   const row=modes[mask.checked?'causal':'full'][i];
   document.querySelector('#rows').innerHTML=row.html;
   document.querySelector('#output').textContent='O'+(i+1)+' = '+row.display;
   next.disabled=i===query.options.length-1;
   window.attentionFixture={weights:row.weights,output:row.output};
 }
 query.onchange=mask.onchange=render;
 next.onclick=()=>{if(!next.disabled)query.selectedIndex++;render()};
 reset.onclick=()=>{query.selectedIndex=0;mask.checked=true;render()};
 document.addEventListener('keydown',e=>{if(e.key==='Escape')reset.click()});
 render();'''
 (P/'06-interactive.html').write_text(doc('合成 Attention 逐步查看',body,script))
def component_patterns():
 data={'sizeKiB':64,'rateMbps':100,'colors':{'source':C[1],'link':C[0],'receiver':C[2]}}
 b=['<svg xmlns="http://www.w3.org/2000/svg" id="mechanism" width="900" height="300" viewBox="0 0 900 300" role="group" aria-labelledby="mechanism-title"><title id="mechanism-title">Single-link serialization example</title><rect width="900" height="300" fill="white"/><g fill="#111" font-family="Arial, PingFang SC, sans-serif">']
 for part,x,label,icon in [('source',40,'Source','files'),('link',350,'Link','workflow'),('receiver',660,'Receiver','box')]:
  b.append(f'<g data-part="{part}" data-home-x="{x}"><rect x="{x}" y="70" width="200" height="150" rx="12" fill="white" stroke="{data["colors"][part]}" stroke-width="3"/><text x="{x+100}" y="112" text-anchor="middle" font-family="Chalkboard SE, Arial, sans-serif" font-size="26" font-weight="600">{label}</text>')
  a=Figure('unused');a.parts=[];a.icon(icon,x+77,140,46);b.extend(a.parts);b.append('</g>')
 for n,x,x2,label in [(1,250,340,'send'),(2,560,650,'receive')]:
  b.append(f'<g data-route="{n}" stroke="#111" stroke-width="2.4" fill="none" stroke-linecap="round"><path d="M{x} 145H{x2}"/><path d="M{x2-10} 139L{x2} 145L{x2-10} 151"/></g><text data-route-label="{n}" x="{(x+x2)/2}" y="130" font-size="19" text-anchor="middle">{label}</text>')
 b.append('<text id="mechanism-caption" x="450" y="266" font-size="18" text-anchor="middle">One constant-rate link · t = S / R</text></g></svg>');mechanism=''.join(b).replace('ns0:', '').replace(' xmlns:ns0="http://www.w3.org/2000/svg"', '')
 curve=['<svg xmlns="http://www.w3.org/2000/svg" id="curve" width="900" height="340" viewBox="0 0 900 340" role="img" aria-labelledby="curve-title"><title id="curve-title">Calculated serialization time versus rate</title><rect width="900" height="340" fill="white"/><g fill="#111" font-family="Arial, PingFang SC, sans-serif" font-size="18"><text x="16" y="25">t · ms</text>']
 max_t=64*1024*8/(10*1e6)*1000
 for i,f in enumerate([0,.5,1]):
  y=272-f*230;curve.append(f'<path data-grid="{i}" d="M76 {y}H864" fill="none" stroke="#d3dbe0"/><text id="y-tick-{i}" x="65" y="{y+6}" text-anchor="end">{max_t*f:.1f}</text>')
 for r in [10,50,100,150,200]:
  x=76+(r-10)/190*788;curve.append(f'<text data-x-tick="{r}" x="{x}" y="297" text-anchor="middle">{r}</text>')
 points=' '.join(('M' if i==0 else 'L')+f'{76+(r-10)/190*788:.3f} {272-(64*1024*8/(r*1e6)*1000)/max_t*230:.3f}' for i,r in enumerate(range(10,201,10)))
 curve.append(f'<path id="curve-axis" d="M76 42V272H864" fill="none" stroke="#111" stroke-width="1.8"/><path id="curve-path" d="{points}" fill="none" stroke="#245b77" stroke-width="3"/><circle id="current-point" cx="{76+90/190*788}" cy="249" r="6" fill="#111" stroke="white" stroke-width="2"><title>100 Mbit/s · 5.243 ms</title></circle><text id="x-axis-title" x="864" y="323" text-anchor="end">R · Mbit/s</text><text id="curve-caption" x="76" y="25">S = 64 KiB</text></g></svg>')
 table=''.join(f'<tr><td>{r}</td><td>{64*1024*8/(r*1e6)*1000:.6f}</td></tr>' for r in [10,50,100,150,200])
 template=(P/'07-components.template.html').read_text()
 for k,v in {'MECHANISM':mechanism,'CURVE':''.join(curve),'TABLE':table,'DATA':json.dumps(data),'SCRIPT':(P/'components.js').read_text()}.items():template=template.replace('@@'+k+'@@',v)
 (P/'07-components.html').write_text(template)

def typography_roles():
 a=Figure('Typography roles · one baseline, explicit exceptions',740)
 a.parts[0]=a.parts[0].replace(f'<g font-family="{FONT}"', '<g id="type-system" font-family="Chalkboard SE, Arial, PingFang SC, sans-serif"')
 a.parts.pop() # Replace the generic fixture title with its declared text role.
 def label(id,role,x,y,text,size=19,weight=400,anchor='start',exception=None,family=None,reason=None):
  attrs=f' data-font-exception="{exception}" data-font-reason="{esc(reason)}" font-family="{esc(family)}"' if exception else ''
  a.parts.append(f'<text id="{id}" data-font-role="{role}" x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}"{attrs}>{esc(text)}</text>')
 label('figure-title','title',24,42,'Typography roles · one baseline, explicit exceptions',30,600)
 label('figure-subtitle','subtitle',24,78,'One baseline for figure text; explicit roles may use other faces.',18)
 a.rect(36,132,360,168,'white',C[1],4.8)
 label('loop-title','node-title',56,176,'Agent Loop',26,600)
 label('loop-copy','copy',56,213,'One request, repeated decisions')
 label('loop-field','field',56,248,'status: running',17)
 label('field-note','note',56,279,'A field label uses the baseline.',17)
 a.rect(618,132,300,168,'white',C[0],4.8)
 label('tools-title','node-title',638,176,'Tools',26,600)
 label('tools-copy','copy',638,213,'Run the approved action')
 label('tools-field','field',638,248,'result: returned',17)
 a.parts.append('<path d="M408 220H604" stroke="#111" stroke-width="3" fill="none" marker-end="url(#v)"/><path d="M606 278H410" stroke="#111" stroke-width="3" fill="none" marker-end="url(#v)"/>')
 label('request-label','edge',506,202,'tool call',20,anchor='middle')
 label('result-label','edge',506,260,'result',20,anchor='middle')
 a.rect(24,330,20,16,C[0],'#56666f',1,2)
 label('role-legend','legend',56,345,'Legend · color identifies responsibility')
 label('figure-caption','caption',24,382,'An illustrative request and result, not a guaranteed tool call.',18)
 a.rect(24,416,912,235,'#F5F8FA','#cad3d9',1.2,8)
 label('exception-heading','note',44,452,'Declared exceptions',22,600)
 label('exception-scope','note',44,484,'Each exception has a semantic role, a scope and a reason.',17)
 for x,id,text in [(44,'code','Literal code'),(360,'math','Mathematical notation'),(690,'cjk','CJK fallback')]:
  label(id+'-heading','note',x,526,text,19,600)
 label('code-sample','code',44,568,'if (ok) run();',20,exception='code',family='Courier New, monospace',reason='Literal executable code notation')
 label('math-sample','math',360,568,'t = S / R',24,exception='math',family='Times New Roman, serif',reason='Mathematical expression typography')
 label('cjk-sample','cjk',690,568,'字段说明',22,exception='cjk',family='PingFang SC, sans-serif',reason='Baseline lacks these CJK glyphs')
 label('code-explanation','note',44,610,'Code face, code only.',17)
 label('math-explanation','note',360,610,'Math face, notation only.',17)
 label('cjk-explanation','note',690,610,'Declared glyph fallback.',17)
 label('fixture-note','note',24,688,'Teaching fixture · no measurements or global font mandate.',17)
 label('fixture-limit','note',24,720,'Inspect all roles; in-bounds geometry cannot certify a font system.',17)
 a.save('08-type-roles.svg')

def index():
 profiles=json.loads((ROOT/'assets/profiles.json').read_text())
 fonts=profiles['fontPresets']
 default_font=next(p for p in profiles['profiles'] if p['id']=='mechanism-overview')['preferredFont']
 tabs=''.join(f'<button role="tab" id="case-{i}" aria-selected="false" aria-controls="content"><span class="case-number">{i+1:02d}</span><span><span class="case-name">{esc(c["title"].split("：")[0])}</span><span class="case-detail">{esc(c["title"].split("：")[-1])}</span></span></button>' for i,c in enumerate(CASES))
 font_buttons=''.join(f'<button data-font="{esc(f["id"])}" aria-pressed="false" title="{esc(f["purpose"])}">{esc(f["label"])}</button>' for f in fonts)
 figures={c['file']:(P/c['file']).read_text() for c in CASES if c['kind']=='svg'}
 template=(P/'gallery.template.html').read_text()
 for token,value in {'DEFAULT_FONT':json.dumps(default_font),'TABS':tabs,'FONT_BUTTONS':font_buttons,'CASES':json.dumps(CASES,ensure_ascii=False),'FIGURES':json.dumps(figures,ensure_ascii=False),'FONTS':json.dumps(fonts,ensure_ascii=False)}.items():
  template=template.replace('@@'+token+'@@',value.replace('</script','<\\/script'))
 (P/'fixtures.html').write_text(template)
if __name__=='__main__':
 figures();rich();interactive();component_patterns();typography_roles();index();print('Built eight portable fixtures, including interactive patterns and typography roles.')
