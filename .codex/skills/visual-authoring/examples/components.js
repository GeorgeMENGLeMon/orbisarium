'use strict';
(() => {
  const model = JSON.parse(document.getElementById('pattern-data').textContent);
  const byId = id => document.getElementById(id);
  let state = {sizeKiB:64, rateMbps:100, step:0, focus:'all'};
  const stages = ['准备数据', '按速率送出', '示例接收完成'];
  const explanations = {
    all:['先从 Source 沿箭头读到 Receiver','Source 提供数据，Link 按速率送出比特，Receiver 收到本例的完整数据。上一步／下一步改变过程位置，部件选择只切换职责说明。'],
    source:['Source · 数据来源','本例每次跟踪同一份 S。改变 S 会改变发送所需时间；选中 Source 不会发送数据或改变过程位置。'],
    link:['Link · 串行发送','R 的单位是 bit/s。S 换算为 bit 后，t = S/R 给出送出全部比特所需时间，不包含传播与排队。'],
    receiver:['Receiver · 示例接收端','在这个不模拟丢失和重传的受控例子中，最后一步表示完整数据到达。这里的按步查看不是网络仿真。']
  };
  const time = (size, rate) => size*1024*8/(rate*1e6)*1000;
  const rates = () => Array.from({length:20},(_,i)=>(i+1)*10);
  function values() { return rates().map(rate=>({rateMbps:rate,timeMs:time(state.sizeKiB,rate)})); }
  function updateDiagram() {
    const box=byId('mechanism-box'),svg=byId('mechanism');
    const vertical=box.clientWidth<700,width=vertical?Math.max(300,Math.min(500,box.clientWidth-2)):900,height=vertical?700:300;
    svg.setAttribute('width',width);svg.setAttribute('height',height);svg.setAttribute('viewBox','0 0 '+width+' '+height);svg.style.width=box.classList.contains('fit')?'100%':width+'px';
    for(const [i,node] of [...svg.querySelectorAll('[data-part]')].entries()) {
      node.setAttribute('transform',vertical?'translate('+((width-200)/2-Number(node.dataset.homeX))+' '+(40+220*i-70)+')':'translate(0 0)');
      const selected = node.dataset.part===state.focus;
      node.setAttribute('aria-pressed',String(selected));
      const rect=node.querySelector('rect');rect.setAttribute('stroke',selected?'#111':model.colors[node.dataset.part]);rect.setAttribute('stroke-width',selected?'4.5':'3');
      rect.setAttribute('fill', ['source','link','receiver'][state.step]===node.dataset.part?'#e6f1f8':'white');
    }
    for(const edge of svg.querySelectorAll('[data-route]')) {
      const n=Number(edge.dataset.route),x=width/2,start=198+(n-1)*220,end=252+(n-1)*220;
      const paths=edge.querySelectorAll('path');
      paths[0].setAttribute('d',vertical?'M'+x+' '+start+'V'+end:'M'+(n===1?250:560)+' 145H'+(n===1?340:650));
      paths[1].setAttribute('d',vertical?'M'+(x-6)+' '+(end-10)+'L'+x+' '+end+'L'+(x+6)+' '+(end-10):'M'+(n===1?330:640)+' 139L'+(n===1?340:650)+' 145L'+(n===1?330:640)+' 151');
      const label=svg.querySelector('[data-route-label="'+n+'"]');label.setAttribute('x',vertical?x+38:n===1?295:605);label.setAttribute('y',vertical?(start+end)/2+6:130);
      const active=Number(edge.dataset.route)===state.step;
      edge.setAttribute('stroke',active?'#245b77':'#111');edge.setAttribute('stroke-width',active?'3.6':'2.4');
    }
    byId('mechanism-caption').setAttribute('x',width/2);byId('mechanism-caption').setAttribute('y',vertical?676:266);
    byId('stage-name').textContent=(state.step+1)+' / 3 · '+stages[state.step];
    byId('prev').disabled=state.step===0;byId('next').disabled=state.step===2;
    for(const button of document.querySelectorAll('[data-focus]')) button.setAttribute('aria-pressed',String(button.dataset.focus===state.focus));
    const [title,explain]=explanations[state.focus];const area=byId('part-detail');area.replaceChildren();
    const h=document.createElement('h2');h.textContent=title;const p=document.createElement('p');p.textContent=explain;area.append(h,p);
  }
  function updateCurve() {
    const width=Math.max(300,Math.min(900,byId('curve-box').clientWidth-2));
    const max=time(state.sizeKiB,10),left=76,right=width-24,top=42,bottom=272;
    byId('curve').setAttribute('width',width);byId('curve').setAttribute('viewBox','0 0 '+width+' 340');byId('curve').style.width=width+'px';
    byId('curve-axis').setAttribute('d','M'+left+' '+top+'V'+bottom+'H'+right);
    byId('x-axis-title').setAttribute('x',right);
    byId('curve-caption').setAttribute('x',left);
    for(const grid of byId('curve').querySelectorAll('[data-grid]')) {const y=bottom-Number(grid.dataset.grid)*.5*(bottom-top);grid.setAttribute('d','M'+left+' '+y+'H'+right)}
    const x=r=>left+(r-10)/190*(right-left),y=t=>bottom-t/max*(bottom-top);
    for(const tick of byId('curve').querySelectorAll('[data-x-tick]'))tick.setAttribute('x',x(Number(tick.dataset.xTick)));
    byId('curve-path').setAttribute('d', values().map((d,i)=>(i?'L':'M')+x(d.rateMbps).toFixed(3)+' '+y(d.timeMs).toFixed(3)).join(' '));
    const t=time(state.sizeKiB,state.rateMbps);
    byId('current-point').setAttribute('cx',x(state.rateMbps));byId('current-point').setAttribute('cy',y(t));
    byId('current-point').querySelector('title').textContent=state.rateMbps+' Mbit/s · '+t.toFixed(3)+' ms';
    [0,.5,1].forEach((p,i)=>{const tick=byId('y-tick-'+i);tick.textContent=(max*p).toFixed(max<1?2:1);tick.setAttribute('x',left-10)});
    byId('curve-caption').textContent='S = '+state.sizeKiB+' KiB';
    byId('curve-values').replaceChildren(...values().filter((_,i)=>[0,4,9,14,19].includes(i)).map(d=>{
      const row=document.createElement('tr');for(const v of [d.rateMbps,d.timeMs.toFixed(6)]){const c=document.createElement('td');c.textContent=v;row.append(c)}return row;
    }));
    byId('rate-value').textContent=state.rateMbps+' Mbit/s';byId('calculation').textContent=state.sizeKiB+' × 1024 × 8 ÷ ('+state.rateMbps+' × 10⁶) × 1000';byId('result').textContent=t.toFixed(3)+' ms';
    window.componentFixture={...state,timeMs:t,curve:values()};
  }
  function update(){updateDiagram();updateCurve()}
  function locate(part){
    const view=byId('mechanism-box');if(view.classList.contains('fit'))return;
    if(part==='all'){view.scrollLeft=0;return}
    const node=byId('mechanism').querySelector('[data-part="'+part+'"]');const b=node.getBoundingClientRect(),v=view.getBoundingClientRect();
    view.scrollLeft+=b.left+b.width/2-v.left-view.clientWidth/2;
  }
  function select(part){state.focus=part;updateDiagram();window.componentFixture.focus=part;locate(part)}
  function advance(delta){state.step=Math.max(0,Math.min(2,state.step+delta));update();locate(['source','link','receiver'][state.step])}
  function downloadable(name,blob){
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  function svgBlob(id){return new Blob([new XMLSerializer().serializeToString(byId(id))],{type:'image/svg+xml;charset=utf-8'})}
  for(const button of document.querySelectorAll('[data-focus]'))button.addEventListener('click',()=>select(button.dataset.focus));
  const buttons=[...document.querySelectorAll('[data-focus]')];buttons.forEach((button,i)=>button.addEventListener('keydown',e=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;e.preventDefault();const n=e.key==='Home'?0:e.key==='End'?buttons.length-1:(i+(e.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;buttons[n].focus();buttons[n].click();
  }));
  for(const group of byId('mechanism').querySelectorAll('[data-part]')){
    group.setAttribute('role','button');group.setAttribute('tabindex','0');group.setAttribute('aria-label','查看 '+group.dataset.part+' 职责');
    group.addEventListener('click',()=>select(group.dataset.part));group.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();select(group.dataset.part)}});
  }
  byId('next').addEventListener('click',()=>advance(1));byId('prev').addEventListener('click',()=>advance(-1));
  byId('size').addEventListener('input',()=>{
    const input=byId('size');const valid=input.value!==''&&input.checkValidity();byId('input-error').hidden=valid;input.setAttribute('aria-invalid',String(!valid));if(!valid)return;state.sizeKiB=Number(input.value);updateCurve();
  });
  byId('rate').addEventListener('input',()=>{state.rateMbps=Number(byId('rate').value);updateCurve()});
  byId('fit').addEventListener('click',()=>{const fit=byId('mechanism-box').classList.toggle('fit');byId('fit').textContent=fit?'原尺寸':'适合栏宽';byId('fit').setAttribute('aria-pressed',String(fit));byId('mechanism-box').scrollLeft=0;updateDiagram()});
  byId('dark').addEventListener('click',()=>{const dark=document.documentElement.classList.toggle('dark');byId('dark').setAttribute('aria-pressed',String(dark))});
  const checks=[...document.querySelectorAll('[data-check]')];const updateChecks=()=>{const n=checks.filter(c=>c.checked).length;byId('progress').value=n;byId('check-count').textContent=n+' / 3'};
  for(const c of checks)c.addEventListener('change',updateChecks);
  byId('reset').addEventListener('click',()=>{
    state={sizeKiB:64,rateMbps:100,step:0,focus:'all'};byId('size').value='64';byId('size').setAttribute('aria-invalid','false');byId('rate').value='100';byId('input-error').hidden=true;checks.forEach(c=>c.checked=false);updateChecks();byId('copy-status').textContent='';byId('mechanism-box').classList.remove('fit');byId('fit').textContent='适合栏宽';byId('fit').setAttribute('aria-pressed','false');update();locate('all');
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape'){select('all');buttons[0].focus()}});
  for(const button of document.querySelectorAll('[data-export]'))button.addEventListener('click',()=>downloadable(button.dataset.export+'.svg',svgBlob(button.dataset.export)));
  byId('csv').addEventListener('click',()=>downloadable('serialization-time.csv',new Blob(['size_KiB,rate_Mbit_per_s,time_ms\n'+values().map(d=>[state.sizeKiB,d.rateMbps,d.timeMs].join(',')).join('\n')+'\n'],{type:'text/csv;charset=utf-8'})));
  byId('save-state').addEventListener('click',()=>downloadable('teaching-view.json',new Blob([JSON.stringify({...state,checked:checks.filter(c=>c.checked).map(c=>c.dataset.check)},null,2)],{type:'application/json'})));
  byId('png').addEventListener('click',async()=>{
    const url=URL.createObjectURL(svgBlob('curve'));try{
      const image=new Image();image.src=url;await image.decode();const canvas=document.createElement('canvas');const v=byId('curve').viewBox.baseVal;canvas.width=2*v.width;canvas.height=2*v.height;canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw Error('PNG unavailable');downloadable('serialization-time.png',blob);byId('copy-status').textContent='已导出当前曲线 PNG。';
    }catch{byId('copy-status').textContent='PNG 导出未完成，可先下载 SVG。'}finally{URL.revokeObjectURL(url)}
  });
  byId('copy').addEventListener('click',async()=>{
    const content=byId('calculation').textContent+' = '+byId('result').textContent;
    try{await navigator.clipboard.writeText(content);byId('copy-status').textContent='已复制当前计算。'}catch{byId('copy-status').textContent='可选择复制：'+content}
  });
  document.documentElement.classList.add('js');update();new ResizeObserver(()=>{updateDiagram();updateCurve()}).observe(byId('curve-box'));
})();
