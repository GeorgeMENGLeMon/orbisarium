import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { BookOpen, Maximize2, Minimize2, PanelRight, X } from "lucide-react";
import { ColleagueMark } from "./ColleagueMark";
import "./IonWorkspace.css";

export default function IonWorkspace({scope, title, source, dialogue, tools, onClose}: {
  scope: string; title: string; source?: ReactNode; dialogue?: ReactNode; tools?: ReactNode; onClose: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const toolsId = useId();
  const body = useRef<HTMLDivElement>(null);
  const showingTools = !!tools && toolsOpen;
  const sizeLabel = expanded ? "缩回 Ion" : "展开 Ion";
  useLayoutEffect(() => setExpanded(false), [scope]);
  useEffect(() => {
    if (!showingTools) return;
    function resume(event: KeyboardEvent) {
      if (!(event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) || event.isComposing) return;
      const input = body.current?.querySelector<HTMLElement>("#rs-recall-input");
      if (!input || input.getClientRects().length) return;
      setToolsOpen(false);
      requestAnimationFrame(() => input.focus({preventScroll:true}));
    }
    window.addEventListener("keydown", resume);
    return () => window.removeEventListener("keydown", resume);
  }, [showingTools]);

  return <div className="stream-inspect ion-workspace" data-expanded={expanded}>
    <header className="ion-header">
      <h2 className="ion-identity" aria-label={`Ion · ${title}`}>
        <ColleagueMark/><span title={title}>{title}</span>
      </h2>
      <div className="ion-header-actions">
        {source && <details className="ion-context"><summary aria-label="当前阅读资料" title="当前阅读资料"><BookOpen size={17}/></summary>
          <div>{source}</div></details>}
        <button type="button" className="rs-tool ion-resize" onClick={() => setExpanded(value => !value)}
          title={sizeLabel} aria-label={sizeLabel} aria-pressed={expanded}>
          {expanded ? <Minimize2 size={17}/> : <Maximize2 size={17}/>}
        </button>
        {tools && <button type="button" className="rs-tool" onClick={() => setToolsOpen(value => !value)}
          title="研究工具" aria-label="研究工具" aria-controls={toolsId} aria-expanded={showingTools}><PanelRight size={18}/></button>}
        <button type="button" className="rs-tool" onClick={onClose} title="关闭面板" aria-label="关闭面板"><X size={18}/></button>
      </div>
    </header>
    <div className="ion-body" data-tools={showingTools} ref={body}>
      <div className="ion-dialogue">{dialogue}</div>
      {tools && <aside className="ion-tools-pane" id={toolsId} hidden={!showingTools} aria-label="研究工具">{tools}</aside>}
    </div>
  </div>;
}
