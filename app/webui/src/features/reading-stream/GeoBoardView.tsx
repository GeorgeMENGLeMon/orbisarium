import GeoDirectory from "./GeoDirectory";
import { useEffect, useState } from "react";
import { geoCommand, getGeoBoard, type GeoBoard } from "./observatoryClient";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import "./GeoBoardView.css";

function Source({url,label}:{url:string;label:string}) {
  const safe = publicSourceUrl(url,null);
  return safe ? <a className="rs-library-link" href={safe} target="_blank" rel="noreferrer">{label} ↗</a> : null;
}

export default function GeoBoardView(){
  const [directory,setDirectory]=useState(false);
  const [board,setBoard]=useState<GeoBoard>();
  const [category,setCategory]=useState("");
  const [q,setQuery]=useState("");
  const [offset,page]=useState(0);
  const [tick,reload]=useState(0);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [selected,choose]=useState<Record<string,string>>({});
  const [question,ask]=useState("推理系统的瓶颈在哪里？哪些实验可以成为联系导师的作品？");
  const [claims,edit]=useState<Record<string,string>>({});
  const versions=Object.keys(selected);
  useEffect(()=>{
    let active=true;
    const id=setTimeout(()=>{
      getGeoBoard(category,q,offset).then(x=>{if(active)setBoard(x);},
        ()=>{if(active)setError("读取失败，请检查本地工作台连接。");});
    },180);
    return ()=>{active=false;clearTimeout(id);};
  },[category,q,offset,tick]);

  async function run(action:string,body:unknown){
    setBusy(true); setError("");
    try {
      await geoCommand(action,body);
      if(action==="draft") choose({});
      reload(t=>t+1);
    } catch {setError("未完成操作。请检查来源状态、模型预算或材料版本，再刷新列表。");}
    finally {setBusy(false);}
  }
  function toggle(version:string,title:string){
    const next={...selected};
    if(next[version])delete next[version]; else next[version]=title;
    choose(next);
  }
  const draft=(useModel:boolean)=>run("draft",{versions,question,useModel});
  const disabled=busy||!versions.length||question.trim().length<2;
  return <section className="geo-board" aria-label="Geo 科技观察">
    <div className="geo-row"><button aria-pressed={!directory} onClick={()=>setDirectory(false)}>研究观察</button><button aria-pressed={directory} onClick={()=>setDirectory(true)}>机构与人物档案</button></div>
    {directory?<GeoDirectory/>:<>
    <header><div><small>GEO　/　OBSERVATORY</small><h2>科技趋势与研究机会</h2></div>
      <button disabled={busy} onClick={()=>run("refresh",{})}>{busy?"处理中…":"采集公开来源"}</button>
    </header>
    {error&&<p role="alert">{error} <button onClick={()=>{setError("");reload(t=>t+1);}}>重读</button></p>}
    {!board ? <p>正在读取观察记录…</p> : <>
      <details><summary>{board.scans.filter(s=>s.status==="ok").length} / {board.scans.length} 个来源最近检查成功 · 查看时间和岗位变化</summary>
        <p>新增按首次观察计算。连续两次未见仅标疑似下架。岗位数无法直接推断裁员或实际入职。</p>
        {board.scans.map(s=><div key={s.url}><Source url={s.url} label={s.publisher}/> · {s.checked.slice(0,16)} UTC · {s.status==="ok"?s.total+" 条":s.status}
          {s.category==="岗位"&&s.status==="ok"&&(s.added===null?" · 首次基线":" · 首次出现 "+s.added+" · 新疑似下架 "+s.missing)}</div>)}
      </details>
      <div className="geo-compose">
        <label>研究问题<input value={question} maxLength={500} onChange={e=>ask(e.target.value)}/></label>
        {versions.map(v=><button key={v} onClick={()=>toggle(v,"")}>{selected[v].slice(0,32)} ×</button>)}
        <div className="geo-row">
          <button disabled={disabled} onClick={()=>draft(false)}>保存本地证据笺 · {versions.length}/8</button>
          <button disabled={disabled||!board.modelReady} onClick={()=>draft(true)}>Geo 模型分析 · 付费</button>
          <small>{board.modelReady?"仅发送问题与所选公开摘录":"未配置模型，支持离线核对"} · Radar 仅本地可读</small>
        </div>
      </div>
      {board.judgments.length>0&&<details><summary>已审阅判断 · 最近 {board.judgments.length} 条</summary>
        {board.judgments.map(j=><p key={j.created_at}>{j.created_at.slice(0,10)}　{j.topic_key.slice(4)}<br/>{j.claim_text}</p>)}</details>}
      {board.drafts.map((d,i)=><details key={d.id} open={i===0&&d.status==="pending_review"}>
        <summary>{d.status==="approved"?"已审阅":"待审阅"} · {d.modelUsed?d.model:"离线摘录"}　{d.question}</summary>
        {Object.entries(d.analysis).map(([k,v])=><p key={k}><b>{k}　</b>{v}</p>)}
        {d.refs.map((r,n)=><details key={r.version}><summary>[{n+1}] {r.title}</summary><p>{r.excerpt}</p><Source url={r.url} label="原文"/> · {r.version}</details>)}
        {d.status==="pending_review"&&<>
          <textarea aria-label="我的判断" maxLength={5000} placeholder="核查证据后写下你的判断、反证与下一步" value={claims[d.id]??""} onChange={e=>edit({...claims,[d.id]:e.target.value})}/>
          <button disabled={busy||(claims[d.id]??"").trim().length<2} onClick={()=>run("review/"+d.id,{claim:claims[d.id],humanReviewed:true})}>已核验，追加我的判断</button>
        </>}
      </details>)}
      <div className="geo-row">{["",...Object.keys(board.counts)].map(c=><button key={c} aria-pressed={category===c} onClick={()=>{setCategory(c);page(0);}}>{c?c+" "+board.counts[c]:"全部"}</button>)}</div>
      <input aria-label="搜索观察记录" placeholder="搜索标题、机构、导师或 Radar 方向，如 KV、Evaluation、MIT" value={q} maxLength={120} onChange={e=>{setQuery(e.target.value);page(0);}}/>
      <div className="geo-row"><small>共 {board.total} 条 · 第 {1+Math.floor(offset/30)} 页</small>
        <button disabled={!offset} onClick={()=>page(offset-30)}>上一页</button>
        <button disabled={offset+30>=board.total} onClick={()=>page(offset+30)}>下一页</button></div>
      {board.items.map((x,i)=><article key={x.version+x.title+x.publisher+i}>
        <small>{x.category}　/　{x.publisher}　·　{x.published||"发布日期未知"}　·　核查 {x.checked.slice(0,10)}</small>
        <details><summary>{x.title}</summary><p>{x.body}</p><Source url={x.url} label="打开来源"/></details>
        {x.version&&<button disabled={busy||(!selected[x.version]&&versions.length>=8)} aria-pressed={!!selected[x.version]} onClick={()=>toggle(x.version,x.title)}>{selected[x.version]?"已选 ✓":"＋ 选为证据"}</button>}
      </article>)}
    </>}
    </>}
  </section>;
}
