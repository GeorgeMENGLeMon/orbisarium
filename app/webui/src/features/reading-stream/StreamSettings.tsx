import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
import { Check, Cpu, Database, Monitor, Moon, PanelLeft, PanelRight, RotateCcw, RotateCw, ShieldCheck, Sun, Wrench, X, type LucideIcon } from "lucide-react";
import { getToolCatalog, getWorkspacePresets, refreshWorkspaceSources, runRevisionDemo, type KernelScoreReport, type RevisionDemoResult, type StreamState, type ToolCatalogPayload, type WorkspaceInfo, type WorkspacePreset, type WorkspaceRefreshReceipt } from "./client";
import "./StreamSettings.css";

export type Appearance = "system" | "light" | "dark";
const appearances = [["system", "跟随系统", Monitor], ["light", "浅色", Sun], ["dark", "深色", Moon]] as const;
const hands = [["left", "Left", PanelLeft], ["right", "Right", PanelRight]] as const;
const sizes = [[14, "Small"], [16, "Medium"], [18, "Large"]] as const;

function Choices<T extends string | number>({label, options, value, disabled, onChange}: {
  label: string; options: readonly (readonly [T, string, LucideIcon?])[];
  value?: T; disabled?: boolean; onChange: (value: T) => void;
}) {
  const name = useId();
  return <fieldset className="rs-pref-row" disabled={disabled}>
    <legend>{label}</legend>
    <div className="rs-pref-track" style={{"--slots": options.length} as CSSProperties}>
      {options.map(([key, text, Icon]) => <label key={key}>
        <input type="radio" name={name} value={key} checked={key === value} onChange={() => onChange(key)}/>
        <span>{Icon && <Icon size={18} aria-hidden="true"/>}{text}</span>
      </label>)}
    </div>
    {typeof value === "number" && <output className="rs-pref-size-value">{Math.round(value / 16 * 100)}%</output>}
  </fieldset>;
}

function ThemePreview({theme}: {theme: Appearance}) {
  return <span className="rs-pref-preview" data-theme={theme} aria-hidden="true">
    <span className="rs-pref-mini-rail"><i/><i/><i/></span>
    <span className="rs-pref-mini-list"><i/><i/><i/></span>
    <span className="rs-pref-mini-page"><b/><i/><i/><i/><i/></span>
  </span>;
}

export default function StreamSettings({opener, theme, hand, disabled, fontSize = 16, onFontSize, onTheme, onHand, onClose, kernelScores, workspace, onStreamRefreshed}: {
  opener: RefObject<HTMLButtonElement | null>;
  theme: Appearance; hand?: StreamState["hand"]; disabled: boolean;
  fontSize?: number; onFontSize?: (fontSize: number) => void;
  onTheme: (theme: Appearance) => void; onHand: (hand: StreamState["hand"]) => void; onClose: () => void;
  kernelScores?: KernelScoreReport;
  workspace?: WorkspaceInfo;
  onStreamRefreshed?: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const content = useRef<HTMLElement>(null);
  const id = useId();
  const closeButton = useRef<HTMLButtonElement>(null);
  const dismiss = useRef(onClose);
  dismiss.current = onClose;
  const hasKernelSection = Boolean(onStreamRefreshed);
  const isWorkspace = workspace?.mode === "workspace";
  const [section, setSection] = useState<"appearance" | "kernel">("appearance");
  const [toolCatalog, setToolCatalog] = useState<ToolCatalogPayload | null>(null);
  const [presets, setPresets] = useState<WorkspacePreset[]>([]);
  const [selectedPreset, setSelectedPreset] = useState<string>("lilian-weng");
  const [refreshBusy, setRefreshBusy] = useState(false);
  const [refreshReceipt, setRefreshReceipt] = useState<WorkspaceRefreshReceipt | null>(null);
  const [refreshError, setRefreshError] = useState("");
  const [revBusy, setRevBusy] = useState(false);
  const [revResult, setRevResult] = useState<RevisionDemoResult | null>(null);
  const [revError, setRevError] = useState("");

  useEffect(() => {
    if (!hasKernelSection || section !== "kernel") return;
    let alive = true;
    getToolCatalog().then(data => { if (alive) setToolCatalog(data); }).catch(() => {});
    if (isWorkspace) {
      getWorkspacePresets().then(data => {
        if (alive) {
          setPresets(data.presets);
          if (data.presets.length && !data.presets.some(p => p.id === selectedPreset)) {
            setSelectedPreset(data.presets[0].id);
          }
        }
      }).catch(() => {});
    }
    return () => { alive = false; };
  }, [hasKernelSection, section, isWorkspace]);

  async function triggerWorkspaceRefresh() {
    setRefreshBusy(true);
    setRefreshError("");
    try {
      const res = await refreshWorkspaceSources(selectedPreset === "__all__" ? undefined : selectedPreset, selectedPreset === "__all__" ? 2 : 3);
      setRefreshReceipt(res);
      if (res.fetchedCount > 0) onStreamRefreshed?.();
    } catch {
      setRefreshError("手动刷新公开信源失败，只读个人原库与旁路状态未受破坏。");
    } finally {
      setRefreshBusy(false);
    }
  }

  async function triggerRevision(action: "simulate" | "reset") {
    setRevBusy(true);
    setRevError("");
    try {
      const res = await runRevisionDemo(action);
      setRevResult(res);
      onStreamRefreshed?.();
    } catch {
      setRevError("版本修订演示调用失败，请重试。");
    } finally {
      setRevBusy(false);
    }
  }

  function closeToOpener() {
    dialog.current?.close();
    opener.current?.focus({preventScroll:true});
    dismiss.current();
  }

  useLayoutEffect(() => {
    const panel = dialog.current!;
    panel.showModal();
    closeButton.current?.focus({preventScroll:true});
    return () => panel.close();
  }, []);

  return <dialog ref={dialog} className="rs-preferences" aria-labelledby={`${id}-title`}
    onCancel={e => { e.preventDefault(); closeToOpener(); }}
    onKeyDown={e => {
      if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
      e.preventDefault();
      e.stopPropagation();
      closeToOpener();
    }}>
    <aside className="rs-pref-sidebar">
      <h2 id={`${id}-title`}>设置</h2>
      <nav aria-label="设置分类">
        <a href={`#${id}-appearance`} aria-current={section === "appearance" ? "page" : undefined} onClick={e => {
          e.preventDefault();
          setSection("appearance");
          content.current?.scrollTo({top:0});
          content.current?.focus({preventScroll:true});
        }}><Sun size={18} aria-hidden="true"/><span>外观</span></a>
        {hasKernelSection && <a href={`#${id}-kernel`} data-testid="settings-kernel-tab"
          aria-current={section === "kernel" ? "page" : undefined} onClick={e => {
            e.preventDefault();
            setSection("kernel");
            content.current?.scrollTo({top:0});
            content.current?.focus({preventScroll:true});
          }}><Cpu size={18} aria-hidden="true"/><span>{isWorkspace ? "工作区与内核" : "内核与演示"}</span></a>}
      </nav>
    </aside>
    <button ref={closeButton} className="rs-pref-close" type="button" aria-label="关闭设置" title="关闭设置" onClick={closeToOpener}>
      <X size={20} aria-hidden="true"/>
    </button>
    <section ref={content} id={`${id}-${section}`} className="rs-pref-content" tabIndex={-1} aria-labelledby={`${id}-${section}-title`}>
      <div className="rs-pref-content-inner">
        {section === "appearance" ? <>
          <h3 id={`${id}-appearance-title`}>外观</h3>
          <fieldset className="rs-pref-row rs-pref-theme">
            <legend>主题</legend>
            <div className="rs-pref-themes">
              {appearances.map(([key, label, Icon]) => <label key={key}>
                <input type="radio" name={`${id}-theme`} value={key} checked={key === theme} onChange={() => onTheme(key)}/>
                <span className="rs-pref-theme-option">
                  <ThemePreview theme={key}/>
                  <span className="rs-pref-theme-label"><Icon size={16} aria-hidden="true"/>{label}<Check className="rs-pref-check" size={16} aria-hidden="true"/></span>
                </span>
              </label>)}
            </div>
          </fieldset>
          <Choices label="布局方向" options={hands} value={hand} disabled={disabled} onChange={onHand}/>
          <Choices label="界面大小" options={sizes} value={fontSize} disabled={!onFontSize} onChange={value => onFontSize?.(value)}/>
        </> : <>
          <h3 id={`${id}-kernel-title`}>{isWorkspace ? "工作区与内核" : "内核与演示工具"}</h3>

          {isWorkspace && workspace ? <div className="rs-pref-card" data-testid="workspace-status-card">
            <div className="rs-pref-card-title"><Database size={16} /><strong>真实个人工作库（只读投影）与手动信源刷新</strong></div>
            <p className="rs-pref-desc">只读原库：<code>{workspace.sourceRoot}</code>（SQLite <code>mode=ro</code>，零写入）<br/>旁路状态：<code>{workspace.overlayRoot}</code>（保存批注、收藏、关注与增量抓取）</p>
            <p className="rs-pref-desc">当前规模：<strong>{workspace.totalItems} 篇</strong>（公开 {workspace.publicItems} · 仅本地私有 {workspace.privateItems}）· Source Atlas {workspace.sourceAtlasCount} 追踪对象 + {workspace.sourceAtlasNotesCount} 篇深研笔记</p>
            <div className="rs-pref-btn-row">
              <select aria-label="选择要手动刷新的公开信源" className="rs-pref-btn" value={selectedPreset} disabled={refreshBusy}
                onChange={e => setSelectedPreset(e.target.value)}>
                {presets.map(p => <option key={p.id} value={p.id}>{p.name} ({p.kind})</option>)}
                <option value="__all__">全部启用预设（每个最多 2 篇）</option>
              </select>
              <button type="button" className="rs-pref-btn primary" data-testid="workspace-manual-refresh" disabled={refreshBusy}
                onClick={() => void triggerWorkspaceRefresh()}>
                <RotateCw size={14} aria-hidden="true" />{refreshBusy ? "正在手动刷新…" : "手动刷新公开信源"}
              </button>
            </div>
            {refreshReceipt && <div className="rs-pref-receipt" role="status" data-testid="workspace-refresh-receipt">
              <p><strong>刷新完成（{refreshReceipt.status}）</strong>：新增 {refreshReceipt.fetchedCount} 篇 · 跳过已有 {refreshReceipt.skippedExistingCount} 篇 · 失败 {refreshReceipt.failedCount} 条</p>
              <p>核查时间：{refreshReceipt.checkedAt}（所有新全文均落入旁路 overlay，不改写只读原库）</p>
            </div>}
            {refreshError && <p role="alert">{refreshError}</p>}
          </div> : <div className="rs-pref-card">
            <div className="rs-pref-card-title"><ShieldCheck size={16} /><strong>UC-07 来源换版（V1 → V2）与 409 版本锁演示</strong></div>
            <p className="rs-pref-desc">对 <em>Azure Cobalt 200</em> 条目注入顶部修订说明以生成新版本指纹，验证旧版批注自动归入 <code>stale</code> 待核对集合、旧版位置写入被 HTTP 409 拦截。</p>
            <div className="rs-pref-btn-row">
              <button type="button" className="rs-pref-btn primary" data-testid="demo-simulate-v2" disabled={revBusy} onClick={() => void triggerRevision("simulate")}>
                模拟来源修订（V1 → V2）
              </button>
              <button type="button" className="rs-pref-btn" data-testid="demo-reset-v1" disabled={revBusy} onClick={() => void triggerRevision("reset")}>
                <RotateCcw size={14} />重置回 V1
              </button>
            </div>
            {revResult && <div className="rs-pref-receipt" role="status" data-testid="demo-revision-receipt">
              <p><strong>{revResult.message}</strong></p>
              <p>版本变化：<code>{revResult.previousVersionId.slice(-12)}</code> → <code>{revResult.currentVersionId.slice(-12)}</code> · Active 批注：{revResult.activeAnnotations} · Stale 批注：{revResult.staleAnnotations} · 409 拦截验证：HTTP {revResult.staleGuardStatus}</p>
            </div>}
            {revError && <p role="alert">{revError}</p>}
          </div>}

          {kernelScores && <div className="rs-pref-card">
            <div className="rs-pref-card-title"><Cpu size={16} /><strong>Kernel 五维概率价值打分与热/温/冷分层（报告 §3.3.2）</strong></div>
            <p className="rs-pref-desc">Hot：{kernelScores.counts.hot} · Warm：{kernelScores.counts.warm} · Cold：{kernelScores.counts.cold}（阈值 Hot ≥ {kernelScores.thresholds.hot}，Cold &lt; {kernelScores.thresholds.cold}{kernelScores.items.length > 20 ? ` · 下表展示前 20 / 共 ${kernelScores.items.length} 篇` : ""}）</p>
            <table className="rs-pref-table">
              <thead><tr><th>资料</th><th>P(V=1)</th><th>分层</th><th>一手 I</th><th>匹配 R</th><th>分歧 ΔH</th><th>桥接 C</th><th>衰减</th></tr></thead>
              <tbody>{kernelScores.items.slice(0, 20).map(row => <tr key={row.itemId}>
                <td><strong>{row.title}</strong></td>
                <td>{row.probability.toFixed(2)}</td>
                <td><span className={`rs-tier-tag rs-tier-${row.tier}`}>{row.tier.toUpperCase()}</span></td>
                <td>{row.dimensions.independence.toFixed(2)}</td>
                <td>{row.dimensions.relevance.toFixed(2)}</td>
                <td>{row.dimensions.discrepancy.toFixed(2)}</td>
                <td>{row.dimensions.bridge.toFixed(2)}</td>
                <td>-{row.dimensions.decayCost.toFixed(2)}</td>
              </tr>)}</tbody>
            </table>
          </div>}

          {toolCatalog && <div className="rs-pref-card">
            <div className="rs-pref-card-title"><Wrench size={16} /><strong>Agent ToolHarness 白名单与失败关闭预算账本（报告 §3.3 / §3.4.1）</strong></div>
            <p className="rs-pref-desc">预算状态：已预估 <strong>${toolCatalog.budget.spentUsd.toFixed(4)}</strong> / 上限 ${toolCatalog.budget.limitUsd.toFixed(2)} · 调用次数 {toolCatalog.budget.calls} · 失败关闭锁：{toolCatalog.budget.failClosedLocked ? "LOCKED" : "OPEN"}</p>
            <ul className="rs-pref-tool-list">{toolCatalog.tools.map(t => <li key={t.name}>
              <strong>{t.label}</strong> <code>{t.name}</code>{t.requires_version_lock && <span className="rs-tier-tag">版本锁</span>}
              <p>{t.description}</p>
            </li>)}</ul>
          </div>}
        </>}
      </div>
    </section>
  </dialog>;
}
