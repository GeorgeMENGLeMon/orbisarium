#!/usr/bin/env node
// Diagnostic only: no source edits, automatic repairs, network or input scripts.
import {readFile,writeFile,stat,rename,rm} from 'node:fs/promises';
import {basename,dirname,extname,join} from 'node:path';
import {randomUUID} from 'node:crypto';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const args=process.argv.slice(2),file=args[0],output=args.includes('--out')?args[args.indexOf('--out')+1]:null;
let browser;
try{
 if(!file)throw Error('Usage: node inspect-svg.mjs figure.svg [--out report.json]');
 if(output){
  if(extname(output).toLowerCase()!=='.json')throw Error('Report output must be a .json file, never the editable SVG');
  let existing;try{existing=await stat(output);}catch(e){if(e.code!=='ENOENT')throw e;}
  if(existing){
   const source=await stat(file);if(source.dev===existing.dev&&source.ino===existing.ino)throw Error('Report output aliases the source file');
   let previous;try{previous=JSON.parse(await readFile(output,'utf8'));}catch{throw Error('Refusing to overwrite unrelated output');}
   if(previous.schemaVersion!==1||!Array.isArray(previous.errors))throw Error('Refusing to overwrite unrelated output');
  }
 }
 const input=await readFile(file,'utf8');
 const {chromium}=require(process.env.VISUAL_PLAYWRIGHT_MODULE||'playwright');
 browser=await chromium.launch({headless:true,...(process.env.VISUAL_BROWSER_EXECUTABLE?{executablePath:process.env.VISUAL_BROWSER_EXECUTABLE}:{})});
 const page=await browser.newPage({javaScriptEnabled:false,viewport:{width:1600,height:1200}});
 await page.route('**/*',route=>route.abort());
 await page.setContent('<main id="target"></main>');
 const report=await page.evaluate(async raw=>{
  const errors=[],needsReview=[],warnings=[],metrics={texts:0,edges:0,captions:0};
  const add=(list,code,object,detail)=>{if(!list.some(x=>x.code===code&&x.object===object&&x.detail===detail))list.push({code,object,detail});};
  const error=(...x)=>add(errors,...x),review=(...x)=>add(needsReview,...x);
  const doc=new DOMParser().parseFromString(raw,'image/svg+xml');
  if(doc.querySelector('parsererror')||doc.documentElement.localName!=='svg')return {errors:[{code:'invalid_svg',object:'document',detail:'Not valid SVG XML'}],needsReview,metrics};
  const svg=doc.documentElement;
  for(const script of svg.querySelectorAll('script')){review('input_script','document','Input scripts are disabled and excluded from measurement');script.remove();}
  for(const item of [svg,...svg.querySelectorAll('*')]){
   for(const attr of [...item.attributes]){
    if(/^on/i.test(attr.name)){review('input_event',item.id||item.localName,'Input event handlers are disabled');item.removeAttribute(attr.name);}
    if(['href','xlink:href'].includes(attr.name)&&!attr.value.startsWith('#')){
     review('external_resource',item.id||item.localName,attr.value.startsWith('data:')?'Embedded image content requires separate review':'External resource blocked; input is not self-contained');item.removeAttribute(attr.name);
    }
   }
  }
  document.querySelector('#target').append(document.importNode(svg,true));
  const root=document.querySelector('#target svg');
  await document.fonts.ready;
  const view=root.viewBox.baseVal;
  const bounds=view.width>0?{x:view.x,y:view.y,width:view.width,height:view.height}:{x:0,y:0,width:root.width.baseVal.value,height:root.height.baseVal.value};
  if(!(bounds.width>0&&bounds.height>0))error('missing_dimensions','document','A positive viewBox or explicit width/height is required');
  const byID=new Map();
  for(const item of root.querySelectorAll('[id]')){if(byID.has(item.id))error('duplicate_id',item.id,'Internal references are ambiguous');else byID.set(item.id,item);}
  for(const item of [root,...root.querySelectorAll('*')])for(const attr of item.attributes){
   const ids=[...attr.value.matchAll(/url\(\s*["']?#([^\s)"']+)["']?\s*\)/g)].map(m=>m[1]);
   if(['href','xlink:href'].includes(attr.name)&&attr.value.startsWith('#'))ids.push(attr.value.slice(1));
   for(const id of ids)if(!byID.has(id))error('missing_reference',item.id||item.localName,id);
   if(/url\(/.test(attr.value)&&!/url\(\s*["']?#/.test(attr.value))review('external_resource',item.id||item.localName,'External CSS resource blocked or not measured');
  }
  if(root.querySelector('foreignObject,filter,mask'))review('complex_paint','document','foreignObject/filter/mask painting needs actual visual review');
  if(root.querySelector('style'))review('stylesheet','document','Style rules and external font availability require separate review');
  const matrix=item=>root.getScreenCTM().inverse().multiply(item.getScreenCTM());
  const transformed=(item,p)=>new DOMPoint(p.x,p.y).matrixTransform(matrix(item));
  const box=item=>{
   const b=item.getBBox(),m=matrix(item),pts=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]].map(([x,y])=>new DOMPoint(x,y).matrixTransform(m));
   const xs=pts.map(p=>p.x),ys=pts.map(p=>p.y);return {x:Math.min(...xs),y:Math.min(...ys),width:Math.max(...xs)-Math.min(...xs),height:Math.max(...ys)-Math.min(...ys)};
  };
  const inside=(p,b,pad=0)=>p.x>b.x-pad&&p.x<b.x+b.width+pad&&p.y>b.y-pad&&p.y<b.y+b.height+pad;
  const intersects=(a,b)=>a.x<b.x+b.width&&a.x+a.width>b.x&&a.y<b.y+b.height&&a.y+a.height>b.y;
  const fonts=new Set();
  const texts=[...root.querySelectorAll('text')].filter(t=>t.textContent.trim()&&!t.closest('defs'));
  metrics.texts=texts.length;
  for(const text of texts){
   const b=box(text),cs=getComputedStyle(text);fonts.add(cs.fontFamily);
   const s=cs.stroke!=='none'?(parseFloat(cs.strokeWidth)||0)/2:0;
   if(b.x-s<bounds.x-.5||b.y-s<bounds.y-.5||b.x+b.width+s>bounds.x+bounds.width+.5||b.y+b.height+s>bounds.y+bounds.height+.5)error('text_outside',text.id||text.textContent.slice(0,35),'Transformed text exceeds figure bounds');
  }
  const paths=[...root.querySelectorAll('[data-edge] path,[data-edge] line,[data-edge] polyline,path[marker-end],path[marker-start],line[marker-end],line[marker-start],polyline[marker-end],polyline[marker-start]')].filter(p=>!p.closest('defs'));
  for(const shape of root.querySelectorAll('[marker-start],[marker-end]'))if(!shape.closest('defs')&&!shape.matches('path,line,polyline'))review('unsupported_geometry',shape.id||shape.localName,'Marker-bearing geometry other than path/line/polyline requires visual review');
  metrics.edges=paths.length;
  const samples=new Map();
  for(const path of paths){
   const n=path.getTotalLength(),step=Math.max(1,n/20000),points=[];
   if(n>20000)review('sampling_limit',path.id||path.parentElement.id,'Path sampling capped; detailed geometry unverified');
   for(let d=0;d<n;d+=step)points.push(transformed(path,path.getPointAtLength(d)));
   points.push(transformed(path,path.getPointAtLength(n)));samples.set(path,points);
  }
  const wings=[];
  for(const path of paths)for(const end of ['start','end']){
   const ref=path.getAttribute('marker-'+end);if(!ref)continue;
   const id=ref.match(/#([^\s)"']+)/)?.[1],marker=byID.get(id);
   if(!marker)continue;
   const shape=marker.querySelector('path'),d=shape?.getAttribute('d')||'',cs=shape&&getComputedStyle(shape);
   const supported=shape&&marker.children.length===1&&!marker.hasAttribute('viewBox')&&!shape.hasAttribute('transform')&&cs.fill==='none'&&!/[CZQASHVT]/i.test(d)&&['auto','auto-start-reverse'].includes(marker.getAttribute('orient'));
   if(!supported){review('unsupported_marker',id,'Only a plain open M/L marker without viewBox/transform is measured; inspect this marker visually');continue;}
   const n=path.getTotalLength(),at=end==='end'?n:0,tip=path.getPointAtLength(at),near=path.getPointAtLength(end==='end'?Math.max(0,n-.2):Math.min(.2,n));
   let angle=end==='end'?Math.atan2(tip.y-near.y,tip.x-near.x):Math.atan2(near.y-tip.y,near.x-tip.x);
   if(end==='start'&&marker.getAttribute('orient')==='auto-start-reverse')angle+=Math.PI;
   const k=(marker.getAttribute('markerUnits')||'strokeWidth')==='strokeWidth'?(parseFloat(getComputedStyle(path).strokeWidth)||1):1;
   const rx=marker.refX.baseVal.value,ry=marker.refY.baseVal.value,m=matrix(path),points=[],total=shape.getTotalLength();
   for(let dist=0;dist<=total;dist+=.5){
    const p=shape.getPointAtLength(dist),x=(p.x-rx)*k,y=(p.y-ry)*k;
    points.push(new DOMPoint(tip.x+x*Math.cos(angle)-y*Math.sin(angle),tip.y+x*Math.sin(angle)+y*Math.cos(angle)).matrixTransform(m));
   }
   const square=m.a*m.a+m.b*m.b+m.c*m.c+m.d*m.d,det=m.a*m.d-m.b*m.c;
   const scale=Math.sqrt((square+Math.sqrt(Math.max(0,square*square-4*det*det)))/2);
   wings.push({path,points,pad:(parseFloat(cs.strokeWidth)||0)*k*scale/2});
  }
  const allowed=new Map(),alphaCanvas=document.createElement('canvas');alphaCanvas.width=alphaCanvas.height=1;
  const alphaContext=alphaCanvas.getContext('2d',{willReadFrequently:true});
  for(const group of root.querySelectorAll('[data-edge-label]')){
   metrics.captions++;
   const id=group.dataset.edgeLabel,owner=byID.get(id),path=owner?.matches('path,line,polyline')?owner:owner?.querySelector('path,line,polyline'),plate=group.querySelector('[data-label-backdrop]'),text=group.querySelector('text');
   if(!path||!plate||!text){error('caption_contract',id,'Caption needs a referenced edge, text and backdrop');continue;}
   const b=box(plate),t=box(text),cs=getComputedStyle(plate);
   let colorOpaque=false;
   if(CSS.supports('color',cs.fill)){
    alphaContext.clearRect(0,0,1,1);alphaContext.fillStyle=cs.fill;alphaContext.fillRect(0,0,1,1);colorOpaque=alphaContext.getImageData(0,0,1,1).data[3]===255;
   }else if(cs.fill!=='none')review('backdrop_paint',id,'Paint server or unknown fill is not assumed opaque');
   let opaque=colorOpaque&&parseFloat(cs.fillOpacity)>=.999;
   for(let parent=plate;parent&&parent!==root.parentElement;parent=parent.parentElement){
    const paint=getComputedStyle(parent);
    if(parseFloat(paint.opacity)<.999||paint.visibility!=='visible'||paint.display==='none'||paint.maskImage!=='none'||paint.clipPath!=='none'||paint.filter!=='none')opaque=false;
   }
   if(!opaque)error('backdrop_not_opaque',id,'Own-edge occlusion requires an opaque local backing');
   if(t.x<b.x||t.y<b.y||t.x+t.width>b.x+b.width||t.y+t.height>b.y+b.height)error('caption_text_outside',id,'Backdrop does not contain actual transformed text');
   if(group.dataset.placement==='inline'&&!samples.get(path)?.some(p=>inside(p,b)))error('label_not_on_owned_edge',id,'Inline caption is detached from its declared relation');
   if(group.dataset.placement==='above'){
    const gap=Math.max(24,(parseFloat(getComputedStyle(text).fontSize)||20)*1.5);
    if(!samples.get(path)?.some(p=>p.x>=b.x&&p.x<=b.x+b.width&&p.y>=b.y+b.height&&p.y<=b.y+b.height+gap))error('label_not_near_owned_edge',id,'Above-line caption has no nearby segment below its backing');
   }
   for(const other of paths)if(other!==path&&samples.get(other).some(p=>inside(p,b,2)))error('backdrop_other_edge',id,other.id||other.parentElement.id||'unnamed relation');
   for(const wing of wings)if(wing.points.some(p=>inside(p,b,wing.pad)))error('backdrop_arrow',id,wing.path.id||wing.path.parentElement.id||'arrow');
   for(const node of root.querySelectorAll('[data-node]')){
    const shape=[...node.children].find(x=>['rect','circle','ellipse','polygon','path'].includes(x.localName));
    if(shape&&intersects(b,box(shape)))error('backdrop_node',id,node.id||'node');
   }
   if(opaque&&group.dataset.placement==='inline')allowed.set(text,path);
  }
  for(const text of texts){
   const b=box(text);
   for(const path of paths){if(allowed.get(text)===path)continue;if(samples.get(path).some(p=>inside(p,b,1.5)))error('text_edge_overlap',text.id||text.textContent.slice(0,35),path.id||path.parentElement.id||'edge');}
  }
  if(root.querySelector('textPath'))review('text_path','document','Text on curved paths requires visual inspection');
  review('font_identity','document','Requested font families are recorded; exact installed face and cross-device metrics are not certified');
  review('semantics','document','Facts, values, professional notation and reader comprehension require independent review');
  return {errors,needsReview,warnings,metrics,requestedFonts:[...fonts],bounds,limits:'Geometry diagnostics for supported SVG constructs; sampling and bounding boxes do not establish visual or semantic acceptance.'};
 },input);
 const result={schemaVersion:1,file:basename(file),status:report.errors.length?'errors':report.needsReview.length?'needs_review':'no_detected_errors',...report};
 const json=JSON.stringify(result,null,2)+'\n';
 if(output){const temp=join(dirname(output),'.visual-check-'+randomUUID()+'.json');try{await writeFile(temp,json,{flag:'wx'});await rename(temp,output);}finally{await rm(temp,{force:true});}}
 process.stdout.write(json);process.exitCode=result.errors.length?1:0;
}catch(e){process.stdout.write(JSON.stringify({schemaVersion:1,status:'unavailable',errors:[{code:'inspection_unavailable',detail:e.message}],needsReview:[]},null,2)+'\n');process.exitCode=2;}
finally{await browser?.close();}
