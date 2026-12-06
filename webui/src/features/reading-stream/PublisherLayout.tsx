import { BookOpen, PanelsTopLeft } from "lucide-react";
import type { StreamItem } from "./client";
import "./PublisherLayout.css";

export function snapshotUrl(item:StreamItem | undefined) {
  if (!item) return undefined;
  const exact = "/api/v1/workbench/reading-stream/publisher-layout/" + encodeURIComponent(item.versionId);
  return item.publisherPresentation?.snapshotUrl === exact ? exact : undefined;
}

export function LayoutSelector({published, onChange}: {
  published:boolean; onChange:(on:boolean)=>void;
}) {
  return <nav className="rs-layout-selector" aria-label="文章排版">
    <div role="group" aria-label="阅读模式" onKeyDown={event => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const buttons = event.currentTarget.querySelectorAll("button");
      const next = event.target === buttons[0];
      buttons[Number(next)].focus();
      onChange(next);
    }}>
      <button type="button" aria-label="专注阅读" title="专注阅读" aria-pressed={!published} onClick={() => onChange(false)}><BookOpen size={18}/></button>
      <button type="button" aria-label="官网排版" aria-pressed={published} title="此版本保存在本机的官网排版" onClick={() => onChange(true)}><PanelsTopLeft size={18}/></button>
    </div>
  </nav>;
}

export function PublisherFrame({url,title,dark}: {url:string; title:string; dark:boolean}) {
  return <iframe title={title + " · 官网排版快照"} className="rs-publisher-frame"
    src={url + "?theme=" + (dark ? "dark" : "light")} loading="lazy"
    sandbox="allow-popups allow-popups-to-escape-sandbox" referrerPolicy="no-referrer"/>;
}
