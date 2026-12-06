import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp, writeFile, readFile, link, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
const cli=new URL('../scripts/inspect-svg.mjs',import.meta.url);
const head='<svg xmlns="http://www.w3.org/2000/svg" width="600" height="260" viewBox="0 0 600 260"><defs><marker id="v" markerUnits="userSpaceOnUse" markerWidth="18" markerHeight="18" refX="16" refY="9" orient="auto"><path d="M2 2 L16 9 L2 16" fill="none" stroke="black" stroke-width="3"/></marker></defs><rect width="600" height="260" fill="white"/>';
const edge='<g id="flow" data-edge="true"><path d="M100 120H480" fill="none" stroke="black" stroke-width="3" marker-end="url(#v)"/></g>';
const caption='<g data-edge-label="flow" data-placement="inline"><rect data-label-backdrop="true" x="216" y="96" width="108" height="44" fill="white"/><text x="270" y="126" font-size="20" text-anchor="middle">request</text></g>';
async function inspect(xml,outputMode=null){
 const dir=await mkdtemp(join(tmpdir(),'visual-svg-test-'));
 try{const file=join(dir,'case.svg');await writeFile(file,xml);let output=[];
 if(outputMode==='same')output=['--out',file];
 if(outputMode==='hardlink'){const alias=join(dir,'alias.json');await link(file,alias);output=['--out',alias];}
 const r=spawnSync(process.execPath,[cli.pathname,file,...output],{encoding:'utf8'});assert.equal(await readFile(file,'utf8'),xml,'Inspector must not alter the source');assert(r.stdout,r.stderr||'No inspector report');return {exit:r.status,...JSON.parse(r.stdout)};}
 finally{await rm(dir,{recursive:true,force:true});}
}
test('opaque caption may mask its own shaft without changing the SVG',async()=>{
 const r=await inspect(head+edge+caption+'</svg>');assert.equal(r.exit,0);assert.deepEqual(r.errors,[]);assert.equal(r.metrics.captions,1);
});
test('caption cannot mask an unrelated relation',async()=>{
 const other='<g id="cross" data-edge="true"><path d="M270 30V200" stroke="black" fill="none"/></g>';
 const r=await inspect(head+edge+other+caption+'</svg>');assert.equal(r.exit,1);assert(r.errors.some(e=>e.code==='backdrop_other_edge'));
});
test('caption cannot mask either wing of an open arrow',async()=>{
 const bad=caption.replace('x="216"','x="440"').replace('x="270"','x="494"');
 const r=await inspect(head+edge+bad+'</svg>');assert.equal(r.exit,1);assert(r.errors.some(e=>e.code==='backdrop_arrow'));
});
test('transformed text outside the actual viewBox is detected',async()=>{
 const r=await inspect(head+'<text x="20" y="40" transform="translate(600 0)" font-size="20">Outside</text></svg>');assert(r.errors.some(e=>e.code==='text_outside'));
});
test('duplicate IDs and broken internal references are separate errors',async()=>{
 const r=await inspect(head+'<g id="same"/><g id="same"/><use href="#absent"/></svg>');assert(r.errors.some(e=>e.code==='duplicate_id'));assert(r.errors.some(e=>e.code==='missing_reference'));
});
test('transparent backing does not authorize text crossing its own edge',async()=>{
 const r=await inspect(head+edge+caption.replace('fill="white"','fill="none"')+'</svg>');assert(r.errors.some(e=>e.code==='backdrop_not_opaque'));
});
test('unknown marker geometry remains explicitly unverified',async()=>{
 const r=await inspect(head.replace('L2 16"','L2 16 Z"')+edge+'</svg>');assert.equal(r.exit,0);assert(r.needsReview.some(e=>e.code==='unsupported_marker'));
});
test('network resources are reported rather than silently fetched',async()=>{
 const r=await inspect(head+'<image href="https://invalid.example/image.png" width="20" height="20"/></svg>');assert(r.needsReview.some(e=>e.code==='external_resource'));
});
test('an above-line caption must actually be near its declared relation',async()=>{
 const far=caption.replace('data-placement="inline"','data-placement="above"').replace('y="96"','y="4"').replace('y="126"','y="34"');
 const r=await inspect(head+edge+far+'</svg>');assert(r.errors.some(e=>e.code==='label_not_near_owned_edge'));
});
test('output may not replace the editable source or a hard-linked alias',async()=>{
 for(const mode of ['same','hardlink']){const r=await inspect(head+edge+caption+'</svg>',mode);assert.equal(r.exit,2);assert.equal(r.status,'unavailable');}
});
test('alpha and unmeasured paint servers never authorize own-shaft masking',async()=>{
 for(const fill of ['rgba(255,255,255,0)','rgba(255,255,255,.4)','#ffffff00','color(srgb 1 1 1 / .4)','url(#g)']){
  const gradient='<defs><linearGradient id="g"><stop stop-color="white" stop-opacity="0"/><stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient></defs>';
  const r=await inspect(head+gradient+edge+caption.replace('fill="white"',`fill="${fill}"`)+'</svg>');assert(r.errors.some(e=>e.code==='backdrop_not_opaque'),fill);
 }
});
test('line geometry with marker is covered rather than silently omitted',async()=>{
 const line='<line id="simple" x1="100" y1="120" x2="480" y2="120" stroke="black" marker-end="url(#v)"/>';
 const r=await inspect(head+line+'</svg>');assert(r.metrics.edges===1||r.needsReview.some(e=>e.code==='unsupported_geometry'));
});
