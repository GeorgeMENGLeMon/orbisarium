import {useEffect,useState} from "react";
import {publicSourceUrl} from "../reader/sourceMarkupPolicy";
import {getProfile,getProfiles,type DirectoryPage,type GeoProfile} from "./observatoryClient";

function Link({url,name}:{url:string;name:string}){
  const safe=publicSourceUrl(url,null);
  return safe?<a href={safe} className="rs-library-link" target="_blank" rel="noreferrer">{name} ↗</a>:null;
}

export default function GeoDirectory(){
  const [category,filter]=useState("");
  const [q,search]=useState("");
  const [offset,page]=useState(0);
  const [path,navigate]=useState<string[]>([]);
  const [data,setData]=useState<DirectoryPage>();
  const [detail,setDetail]=useState<GeoProfile>();
  const [error,fail]=useState(false);
  const [term,find]=useState("");
  const id=path[path.length-1];
  useEffect(()=>{
    let active=true;
    fail(false);
    const timer=setTimeout(()=>{
      getProfiles(category,q,offset).then(x=>{if(active)setData(x);},()=>{if(active)fail(true);});
    },180);
    return ()=>{active=false; clearTimeout(timer);};
  },[category,q,offset]);
  useEffect(()=>{
    setDetail(undefined);find("");
    if(!id)return;
    let active=true;
    fail(false);
    getProfile(id).then(x=>{if(active)setDetail(x);},()=>{if(active)fail(true);});
    return ()=>{active=false;};
  },[id]);
  const related=detail?.neighbors.filter(n=>(n.category+n.title+n.context+n.relation).toLowerCase().includes(term.toLowerCase()))??[];
  return <div className="geo-directory">
    <p>排序优先展示专题团队、研究者线索与学术荣誉。历史关联、团队提及和当期招生分别核实。</p>
    {error&&<p role="alert">档案读取失败，请确认已同步本地资料。</p>}
    <div className="geo-row">{["",...Object.keys(data?.counts??{})].map(c=>
      <button key={c} aria-pressed={category===c} onClick={()=>{filter(c);page(0);navigate([]);}}>{c?c+" "+data?.counts[c]:"全部"}</button>)}</div>
    <input type="search" maxLength={120} aria-label="搜索实体档案" placeholder="姓名、大学、机构、行业、ORCID、实验室或方向" value={q} onChange={e=>{search(e.target.value);page(0);navigate([]);}}/>
    {!data&&!error&&<p>正在读取档案…</p>}
    {data&&!Object.keys(data.counts).length&&<p>尚未同步档案。请在 Radar 生成个人档案目录后执行 Geo 同步。</p>}
    {data&&<div className="geo-columns">
      <div className="geo-results">
        <div className="geo-row"><small>{data.total} 条 · 第 {offset/24+1} 页</small>
        <button disabled={!offset} onClick={()=>page(offset-24)}>上一页</button>
        <button disabled={offset+24>=data.total} onClick={()=>page(offset+24)}>下一页</button></div>
        {data.items.map(x=><button key={x.id} className="geo-hit" aria-pressed={x.id===id} onClick={()=>navigate([x.id])}>
          <small>{x.category} · {x.state}</small><strong>{x.title}</strong>{x.context}
        </button>)}
      </div>
      <div className="geo-detail" key={id} aria-live="polite">
        {path.length>1&&<button onClick={()=>navigate(path.slice(0,-1))}>← 上一份档案</button>}
        {!id&&<p>选择左侧档案，查看研究方向、原始资料和相关机构或人员。</p>}
        {detail&&<>
          <small>{detail.category}　/　{detail.state}　·　资料整理 {detail.checked}</small>
          <h2>{detail.title}</h2><b>{detail.context}</b><p>{detail.summary}</p>
          {detail.fields.map(([key,value],i)=><p key={i}><small>{key}</small><br/>{value}</p>)}
          <div className="geo-row">{detail.sources.map(([name,url],i)=><Link key={i} name={name} url={url}/>)}</div>
          {detail.signals.length>0&&<><h3>最近收录</h3>{detail.signals.map((s,i)=><div key={i}><small>{s.category} {s.published}</small> <Link name={s.title} url={s.url}/></div>)}</>}
          {detail.neighbors.length>0&&<>
            <h3>关联档案 · {related.length}</h3>
            <input aria-label="筛选关联档案" value={term} placeholder="筛选姓名、实验室、关系" onChange={e=>find(e.target.value)}/>
            {related.map((n,i)=><div key={i} className="geo-row">
              <button onClick={()=>navigate([...path,n.id])}>{n.title}</button>
              <small>{n.category} · {n.relation}</small><Link name="依据" url={n.evidence}/>
            </div>)}
          </>}
        </>}
      </div>
    </div>}
  </div>;
}
