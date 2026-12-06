import { useEffect, useId, useState } from "react";
import { FolderOpen, X } from "lucide-react";
import { getToolCatalog, type ToolCatalogPayload } from "./client";
import type { ReadingFile } from "./localReadingFiles";

export function BrowserContextPicker({onAdd,onClose}: {onAdd: (file: ReadingFile) => void; onClose: () => void}) {
  const id = useId();
  const [address,setAddress] = useState("");
  const [passage,setPassage] = useState("");
  const [invalid,setInvalid] = useState(false);
  function add() {
    let url: URL;
    try { url = new URL(address.trim()); } catch { setInvalid(true); return; }
    if (!["https:","http:"].includes(url.protocol) || url.username || url.password) {setInvalid(true); return;}
    const text = passage.trim();
    onAdd({name:url.href,url:url.href,text});
  }
  return <>
    <div className="ion-choice-head"><strong>添加网页</strong><button type="button" aria-label="关闭" onClick={onClose}><X size={14}/></button></div>
    <label htmlFor={id+"-url"}>网址</label>
    <input id={id+"-url"} autoComplete="off" value={address} maxLength={2048} placeholder="https://…" aria-invalid={invalid}
      onChange={e => {setAddress(e.target.value);setInvalid(false);}} onKeyDown={e => {if (e.key === "Enter") {e.preventDefault(); if (!e.nativeEvent.isComposing) add();}}}/>
    <label htmlFor={id+"-quote"}>所选原文（可选）</label>
    <textarea id={id+"-quote"} rows={3} maxLength={4000} value={passage} placeholder="粘贴要对照的段落" onChange={e => setPassage(e.target.value)}/>
    <p>只保存你提供的链接和摘录，供本机查阅。</p>
    {invalid && <p role="alert">请输入不含账号或密码的 HTTP(S) 网页链接。</p>}
    <button type="button" className="ion-picker-primary" disabled={!address.trim()} onClick={add}>添加到上下文</button>
  </>;
}

export function DriveContextPicker({onPick,onClose}: {onPick: () => void; onClose: () => void}) {
  return <>
    <div className="ion-choice-head"><strong>Drive · 本机同步文件</strong><button type="button" aria-label="关闭" onClick={onClose}><X size={14}/></button></div>
    <p>在系统文件选择器中打开已同步的 Drive 文件夹，选择 Markdown、TXT 等文本文件。内容仅在本机查阅。</p>
    <button type="button" className="ion-picker-primary" onClick={onPick}><FolderOpen size={15}/>选择同步文件</button>
  </>;
}

export function BudgetUsage({onClose}: {onClose: () => void}) {
  const [budget,setBudget] = useState<ToolCatalogPayload["budget"]>();
  const [failed,setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    getToolCatalog().then(catalog => {if (current) setBudget(catalog.budget);})
      .catch(() => {if (current) setFailed(true);});
    return () => {current = false;};
  },[]);
  const usd = (amount: number) => "$" + amount.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:4});
  return <>
    <div className="ion-choice-head"><strong>项目用量 · 演示账本</strong><button type="button" aria-label="关闭" onClick={onClose}><X size={14}/></button></div>
    {budget ? <dl className="ion-usage">
      <div><dt>已记账 / 限额</dt><dd>{usd(budget.spentUsd)} / {usd(budget.limitUsd)}</dd></div>
      <div><dt>剩余额度</dt><dd>{usd(budget.remainingUsd)}</dd></div>
      <div><dt>调用次数</dt><dd>{budget.calls}</dd></div>
      <div><dt>账本状态</dt><dd>{budget.failClosedLocked || budget.pending ? "待对账，已锁定" : "可用"}</dd></div>
    </dl> : <p role="status">{failed ? "暂时无法读取项目用量。" : "正在读取项目用量…"}</p>}
  </>;
}
