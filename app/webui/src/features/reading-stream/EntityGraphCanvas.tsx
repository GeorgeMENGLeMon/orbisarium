import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent, type WheelEvent } from "react";
import { ArrowUpRight, Building2, Crosshair, Eye, FileText, GraduationCap, Lightbulb, LocateFixed, Minus, Newspaper, Plus, Quote, RefreshCw, Sparkles, UserRound } from "lucide-react";
import { place, type Position } from "../graph/layout";
import { getEntityGraph, type EntityGraphEdge, type EntityGraphNode, type EntityGraphPayload } from "./client";
import "./EntityGraphCanvas.css";

type Props = {
  initialCenterId?: string;
  onOpenArticle: (itemId: string, sectionId?: string, versionId?: string, quote?: string) => void;
};

const epistemicMeta: Record<EntityGraphEdge["epistemic"], { label: string; color: string; dashed: boolean }> = {
  supported: { label: "已核实出处", color: "#25876c", dashed: false },
  semantic: { label: "报道链接论文", color: "#387fc1", dashed: false },
  candidate: { label: "关注/候选线索", color: "#8361bc", dashed: true },
  hypothesis: { label: "待审研究假设", color: "#c07428", dashed: true },
};

const kindLabels: Record<string, string> = {
  person: "人物",
  organization: "机构 / 发布方",
  original: "公开原文",
  paper: "学术论文",
  report: "编辑报告",
  idea: "编辑假设",
};

const tierMeta: Record<string, { label: string; tone: string }> = {
  hot: { label: "Hot 热存", tone: "#25876c" },
  warm: { label: "Warm 温存", tone: "#c07428" },
  cold: { label: "Cold 冷存", tone: "#64748b" },
};

function wrapLabel(text: string, maxChars = 16): string[] {
  const clean = text.trim();
  if (clean.length <= maxChars) return [clean];
  const words = clean.split(/\s+/);
  if (words.length > 1) {
    let line1 = "";
    let line2 = "";
    for (const w of words) {
      if (!line1 || (line1 + " " + w).length <= maxChars) {
        line1 = line1 ? line1 + " " + w : w;
      } else if (!line2 || (line2 + " " + w).length <= maxChars) {
        line2 = line2 ? line2 + " " + w : w;
      } else {
        line2 = line2.slice(0, Math.max(4, maxChars - 1)) + "…";
        break;
      }
    }
    return line2 ? [line1, line2] : [line1];
  }
  const first = clean.slice(0, maxChars);
  const rest = clean.slice(maxChars);
  return [first, rest.length > maxChars ? rest.slice(0, maxChars - 1) + "…" : rest];
}

function nodeIcon(kind: string) {
  if (kind === "person") return UserRound;
  if (kind === "organization") return Building2;
  if (kind === "paper") return GraduationCap;
  if (kind === "report") return FileText;
  if (kind === "idea") return Lightbulb;
  return Newspaper;
}

export default function EntityGraphCanvas({ initialCenterId, onOpenArticle }: Props) {
  const [payload, setPayload] = useState<EntityGraphPayload | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [centerId, setCenterId] = useState<string>(initialCenterId || "");
  const [perspective, setPerspective] = useState<string>("all");
  const [showExploratory, setShowExploratory] = useState<boolean>(true);
  const [showFullMap, setShowFullMap] = useState<boolean>(false);
  const [selected, setSelected] = useState<{ type: "node" | "edge"; id: string } | null>(null);
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const dragging = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await getEntityGraph();
      setPayload(data);
      setCenterId(prev => {
        if (prev && data.nodes.some(n => n.id === prev)) return prev;
        if (initialCenterId && data.nodes.some(n => n.id === initialCenterId)) return initialCenterId;
        return data.defaultCenterId || data.nodes[0]?.id || "";
      });
    } catch {
      setError("未能加载实体与关注对象关系图，请重试。");
    } finally {
      setLoading(false);
    }
  }, [initialCenterId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (initialCenterId && payload?.nodes.some(n => n.id === initialCenterId)) {
      setCenterId(initialCenterId);
      setSelected({ type: "node", id: initialCenterId });
      setView({ x: 0, y: 0, k: 1 });
    }
  }, [initialCenterId, payload]);

  const neighborhood = useMemo(() => {
    if (!payload || !centerId) {
      return { nodes: [] as EntityGraphNode[], edges: [] as EntityGraphEdge[], positions: {} as Record<string, Position>, excluded: 0, truncated: false };
    }
    const byId = new Map(payload.nodes.map(n => [n.id, n]));
    if (!byId.has(centerId)) {
      return { nodes: [] as EntityGraphNode[], edges: [] as EntityGraphEdge[], positions: {} as Record<string, Position>, excluded: 0, truncated: false };
    }

    const candidateEdges = payload.edges.filter(edge => {
      if (!showFullMap && edge.source !== centerId && edge.target !== centerId) return false;
      return true;
    });

    let excluded = 0;
    const eligibleEdges: EntityGraphEdge[] = [];
    for (const edge of candidateEdges) {
      if (!showExploratory && (edge.epistemic === "candidate" || edge.epistemic === "hypothesis")) {
        excluded += 1;
        continue;
      }
      if (perspective !== "all" && !edge.perspectives.includes(perspective)) {
        excluded += 1;
        continue;
      }
      eligibleEdges.push(edge);
    }

    const orderIds: string[] = [centerId];
    const seen = new Set<string>([centerId]);
    for (const edge of eligibleEdges) {
      for (const id of [edge.source, edge.target]) {
        if (!seen.has(id) && byId.has(id)) {
          seen.add(id);
          orderIds.push(id);
        }
      }
    }
    const truncated = orderIds.length > 20;
    const keptIds = orderIds.slice(0, 20);
    const keptSet = new Set(keptIds);
    const nodes = keptIds.map(id => byId.get(id)!);
    const edges = eligibleEdges.filter(e => keptSet.has(e.source) && keptSet.has(e.target));

    const layoutInput = nodes.map(node => {
      const lines = wrapLabel(node.label);
      const maxLen = Math.max(...lines.map(l => l.length));
      return {
        id: node.id,
        width: Math.min(184, Math.max(78, maxLen * 9 + 18)),
        height: lines.length * 16 + 8,
        label: true,
      };
    });
    let positions: Record<string, Position> = {};
    try {
      const raw = place(
        layoutInput,
        edges.map(e => ({ from: e.source, to: e.target })),
        centerId,
      );
      // Generous radial breathing room so edge pills never crowd neighboring labels
      positions = Object.fromEntries(
        Object.entries(raw).map(([id, pt]) => [id, id === centerId ? pt : { x: Math.round(pt.x * 1.32), y: Math.round(pt.y * 1.32) }]),
      );
    } catch {
      positions = Object.fromEntries(nodes.map((n, i) => {
        if (n.id === centerId) return [n.id, { x: 0, y: 0 }];
        const angle = (i * 137.508 * Math.PI) / 180;
        const r = 180 + (i % 3) * 42;
        return [n.id, { x: Math.round(Math.cos(angle) * r * 1.2), y: Math.round(Math.sin(angle) * r) }];
      }));
    }
    return { nodes, edges, positions, excluded, truncated };
  }, [payload, centerId, perspective, showExploratory, showFullMap]);

  const selectedNode = selected?.type === "node"
    ? payload?.nodes.find(n => n.id === selected.id)
    : (!selected ? payload?.nodes.find(n => n.id === centerId) : undefined);
  const selectedEdge = selected?.type === "edge"
    ? neighborhood.edges.find(e => e.id === selected.id)
    : undefined;

  const scoreItem = selectedNode && payload?.kernelScores.items.find(s => s.itemId === selectedNode.id);

  function zoomBy(delta: number) {
    setView(v => ({ ...v, k: Math.max(0.55, Math.min(2.2, Number((v.k * delta).toFixed(2)))) }));
  }

  function onPointerDown(e: PointerEvent<SVGSVGElement>) {
    if ((e.target as HTMLElement).closest("[data-graph-interactive]")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragging.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
  }
  function onPointerMove(e: PointerEvent<SVGSVGElement>) {
    if (!dragging.current) return;
    const dx = (e.clientX - dragging.current.x) / view.k;
    const dy = (e.clientY - dragging.current.y) / view.k;
    setView(v => ({ ...v, x: dragging.current!.vx + dx, y: dragging.current!.vy + dy }));
  }
  function onPointerUp() {
    dragging.current = null;
  }
  function onWheel(e: WheelEvent<SVGSVGElement>) {
    e.preventDefault();
    zoomBy(e.deltaY < 0 ? 1.09 : 0.92);
  }

  if (loading) {
    return <div className="eg-empty" role="status">正在投影实体与关注对象关系图…</div>;
  }
  if (error || !payload) {
    return <div className="eg-empty" role="alert">
      <p>{error || "关系图暂不可用。"}</p>
      <button type="button" className="eg-btn" onClick={() => void load()}><RefreshCw size={14} />重试</button>
    </div>;
  }

  const nodesById = new Map(payload.nodes.map(n => [n.id, n]));

  return <div className="eg-root" data-testid="entity-graph-canvas">
    <div className="eg-toolbar">
      <div className="eg-perspectives" role="group" aria-label="关系图观察视角">
        {payload.perspectives.map(p => (
          <button
            key={p.id}
            type="button"
            className="eg-pill"
            aria-pressed={perspective === p.id}
            onClick={() => { setPerspective(p.id); setSelected(null); }}
          >{p.label}</button>
        ))}
      </div>
      <div className="eg-controls">
        <label className="eg-toggle">
          <input type="checkbox" checked={showExploratory} onChange={e => setShowExploratory(e.target.checked)} />
          <span>含候选与假设边</span>
        </label>
        <label className="eg-toggle">
          <input type="checkbox" checked={showFullMap} onChange={e => { setShowFullMap(e.target.checked); setView({ x: 0, y: 0, k: e.target.checked ? 0.78 : 1 }); }} />
          <span>全库邻域</span>
        </label>
        <div className="eg-zoom">
          <button type="button" title="缩小" aria-label="缩小" onClick={() => zoomBy(0.85)}><Minus size={14} /></button>
          <span>{Math.round(view.k * 100)}%</span>
          <button type="button" title="放大" aria-label="放大" onClick={() => zoomBy(1.18)}><Plus size={14} /></button>
          <button type="button" title="重置视图" aria-label="重置视图" onClick={() => setView({ x: 0, y: 0, k: 1 })}><LocateFixed size={14} /></button>
        </div>
      </div>
    </div>

    <div className="eg-body">
      <div className="eg-stage-wrap">
        <svg
          className="eg-svg"
          viewBox="-440 -290 880 580"
          role="img"
          aria-label="实体与关注对象局部关系图"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onWheel={onWheel}
        >
          <defs>
            {Object.entries(epistemicMeta).map(([key, cfg]) => (
              <marker
                key={key}
                id={`eg-arrow-${key}`}
                viewBox="0 0 10 10"
                refX="8.5"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill={cfg.color} />
              </marker>
            ))}
          </defs>
          <g transform={`scale(${view.k}) translate(${view.x} ${view.y})`}>
            {neighborhood.edges.map(edge => {
              const a = neighborhood.positions[edge.source];
              const b = neighborhood.positions[edge.target];
              if (!a || !b) return null;
              const dx = b.x - a.x, dy = b.y - a.y;
              const dist = Math.hypot(dx, dy) || 1;
              const padStart = 24, padEnd = 28;
              const x1 = a.x + (dx / dist) * padStart;
              const y1 = a.y + (dy / dist) * padStart;
              const x2 = b.x - (dx / dist) * padEnd;
              const y2 = b.y - (dy / dist) * padEnd;
              const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
              const meta = epistemicMeta[edge.epistemic];
              const isSelected = selected?.type === "edge" && selected.id === edge.id;
              return <g
                key={edge.id}
                className="eg-edge-group"
                data-graph-interactive="true"
                data-selected={isSelected}
                onClick={() => setSelected({ type: "edge", id: edge.id })}
              >
                <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="transparent" strokeWidth={16} />
                <line
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={meta.color}
                  strokeWidth={isSelected ? 2.8 : 1.75}
                  strokeDasharray={meta.dashed ? "5 4" : undefined}
                  markerEnd={`url(#eg-arrow-${edge.epistemic})`}
                  opacity={isSelected ? 1 : 0.85}
                />
                <g transform={`translate(${mx} ${my})`}>
                  <rect
                    x={-Math.max(36, edge.label.length * 6.5)}
                    y={-10}
                    width={Math.max(72, edge.label.length * 13)}
                    height={20}
                    rx={10}
                    className="eg-edge-pill"
                    stroke={isSelected ? meta.color : undefined}
                  />
                  <text textAnchor="middle" dominantBaseline="central" className="eg-edge-text" fill={meta.color}>
                    {edge.label}
                  </text>
                </g>
              </g>;
            })}

            {neighborhood.nodes.map(node => {
              const p = neighborhood.positions[node.id];
              if (!p) return null;
              const isCenter = node.id === centerId;
              const isSelected = selectedNode?.id === node.id;
              const lines = wrapLabel(node.label);
              const Icon = nodeIcon(node.kind);
              const tierColor = node.tier ? tierMeta[node.tier]?.tone : undefined;
              return <g
                key={node.id}
                transform={`translate(${p.x} ${p.y})`}
                className="eg-node-group"
                data-graph-interactive="true"
                data-center={isCenter}
                data-selected={isSelected}
                data-kind={node.kind}
                onClick={() => setSelected({ type: "node", id: node.id })}
                onDoubleClick={() => {
                  setCenterId(node.id);
                  setSelected({ type: "node", id: node.id });
                  setView({ x: 0, y: 0, k: 1 });
                }}
              >
                {isCenter && <circle r={26} className="eg-center-ring" />}
                <circle r={20} className="eg-node-circle" />
                {node.avatarUrl && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(node.avatarUrl) ? (
                  <image href={node.avatarUrl} x={-12} y={-12} width={24} height={24} clipPath="inset(0 round 6px)" />
                ) : (
                  <g transform="translate(-8 -8)" className="eg-node-icon">
                    <Icon size={16} />
                  </g>
                )}
                {tierColor && <circle cx={14} cy={-14} r={4.5} fill={tierColor} className="eg-tier-dot">
                  <title>{node.kernelSummary || ""}</title>
                </circle>}
                <g transform="translate(0 30)">
                  {lines.map((line, i) => (
                    <text key={i} y={i * 14} textAnchor="middle" className="eg-node-label">
                      {line}
                    </text>
                  ))}
                </g>
              </g>;
            })}
          </g>
        </svg>

        <footer className="eg-status-bar">
          <div className="eg-legend">
            {Object.entries(epistemicMeta).map(([key, cfg]) => (
              <span key={key} className="eg-legend-item">
                <i style={{ borderColor: cfg.color, borderStyle: cfg.dashed ? "dashed" : "solid" }} />
                {cfg.label}
              </span>
            ))}
          </div>
          <span className="eg-scope-note">
            {showFullMap ? "全库视图" : "1 跳邻域"} · {neighborhood.nodes.length} 节点 / {neighborhood.edges.length} 边
            {neighborhood.excluded > 0 ? ` · 已过滤 ${neighborhood.excluded}` : ""}
            {neighborhood.truncated ? " · 已截断至 20 节点上限" : ""}
          </span>
        </footer>
      </div>

      <aside className="eg-inspector" aria-label="节点与关系查证">
        {selectedEdge ? (
          <div className="eg-card">
            <div className="eg-card-head">
              <span className="eg-badge" style={{ color: epistemicMeta[selectedEdge.epistemic].color, borderColor: epistemicMeta[selectedEdge.epistemic].color }}>
                {epistemicMeta[selectedEdge.epistemic].label}
              </span>
              <small>{selectedEdge.kind}</small>
            </div>
            <h3>{selectedEdge.label}</h3>
            <p className="eg-edge-route">
              <strong>{nodesById.get(selectedEdge.source)?.label ?? selectedEdge.source}</strong>
              <span> → </span>
              <strong>{nodesById.get(selectedEdge.target)?.label ?? selectedEdge.target}</strong>
            </p>
            {selectedEdge.note && <p className="eg-note">{selectedEdge.note}</p>}
            {selectedEdge.citation && (
              <div className="eg-citation-box">
                <div className="eg-citation-meta">
                  <Quote size={13} />
                  <span>{selectedEdge.citation.label}</span>
                  <code>{selectedEdge.citation.versionId.slice(-10)} · {selectedEdge.citation.sectionId}</code>
                </div>
                <blockquote>{selectedEdge.citation.quote}</blockquote>
                <button
                  type="button"
                  className="eg-primary-btn"
                  onClick={() => onOpenArticle(
                    selectedEdge.citation!.itemId,
                    selectedEdge.citation!.sectionId,
                    selectedEdge.citation!.versionId,
                    selectedEdge.citation!.quote,
                  )}
                >
                  回跳原版正文并高亮 <ArrowUpRight size={14} />
                </button>
              </div>
            )}
            <p className="eg-caveat">
              空间距离仅用于确定性径向排布，不代表证据强度或现实因果；报道链接论文不等于独立复现。
            </p>
          </div>
        ) : selectedNode ? (
          <div className="eg-card">
            <div className="eg-card-head">
              <span className="eg-badge">{kindLabels[selectedNode.kind] ?? selectedNode.kind}</span>
              {selectedNode.tier && (
                <span className="eg-badge" style={{ color: tierMeta[selectedNode.tier]?.tone, borderColor: tierMeta[selectedNode.tier]?.tone }}>
                  {tierMeta[selectedNode.tier]?.label}
                </span>
              )}
            </div>
            <h3>{selectedNode.label}</h3>
            {selectedNode.subtitle && <p className="eg-sub">{selectedNode.subtitle}</p>}
            {selectedNode.versionId && <p className="eg-ver">版本指纹：<code>{selectedNode.versionId}</code></p>}

            <div className="eg-actions">
              {selectedNode.id !== centerId && (
                <button
                  type="button"
                  className="eg-btn"
                  onClick={() => { setCenterId(selectedNode.id); setView({ x: 0, y: 0, k: 1 }); }}
                >
                  <Crosshair size={14} />设为中心展开
                </button>
              )}
              {selectedNode.versionId && (
                <button
                  type="button"
                  className="eg-primary-btn"
                  onClick={() => onOpenArticle(selectedNode.id, undefined, selectedNode.versionId)}
                >
                  打开正文 <ArrowUpRight size={14} />
                </button>
              )}
            </div>

            {scoreItem && (
              <section className="eg-section">
                <h4><Sparkles size={13} /> Kernel 五维概率价值打分（P={scoreItem.probability.toFixed(2)}）</h4>
                <dl className="eg-dims">
                  <div><dt>来源独立性 I(x)</dt><dd>{scoreItem.dimensions.independence.toFixed(2)}</dd></div>
                  <div><dt>关注匹配 R(x,Q)</dt><dd>{scoreItem.dimensions.relevance.toFixed(2)}</dd></div>
                  <div><dt>边界分歧 ΔH(x)</dt><dd>{scoreItem.dimensions.discrepancy.toFixed(2)}</dd></div>
                  <div><dt>图谱桥接 C(x)</dt><dd>{scoreItem.dimensions.bridge.toFixed(2)}</dd></div>
                  <div><dt>衰减代价 -λCost</dt><dd>-{scoreItem.dimensions.decayCost.toFixed(2)}</dd></div>
                </dl>
              </section>
            )}

            {selectedNode.channels && selectedNode.channels.length > 0 && (
              <section className="eg-section">
                <h4><Eye size={13} /> 已核验关注渠道（{selectedNode.channels.length}）</h4>
                <ul className="eg-channel-list">
                  {selectedNode.channels.map((ch, i) => (
                    <li key={ch.id ?? i}>
                      <strong>{ch.kind.toUpperCase()}</strong>
                      <a href={ch.url} target="_blank" rel="noreferrer">{ch.url}</a>
                      {ch.evidenceUrl && <small>归属核验：{ch.evidenceUrl}</small>}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {selectedNode.missingChannels && selectedNode.missingChannels.length > 0 && (
              <section className="eg-section">
                <h4>覆盖缺口提示（同名不自动合并）</h4>
                <ul className="eg-missing-list">
                  {selectedNode.missingChannels.map((m, i) => <li key={i}>{m}</li>)}
                </ul>
              </section>
            )}

            {selectedNode.activity && selectedNode.activity.length > 0 && (
              <section className="eg-section">
                <h4>最近公开动态</h4>
                <ul className="eg-channel-list">
                  {selectedNode.activity.map((act, i) => (
                    <li key={i}>
                      <a href={act.url} target="_blank" rel="noreferrer">{act.title}</a>
                      <small>{act.publishedAt}</small>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        ) : null}

        <div className="eg-quick-jump">
          <small>快速切换中心对象</small>
          <div className="eg-quick-list">
            {payload.nodes
              .filter(n => n.kind === "person" || n.kind === "organization")
              .map(n => (
                <button
                  key={n.id}
                  type="button"
                  className="eg-chip"
                  aria-pressed={centerId === n.id}
                  onClick={() => { setCenterId(n.id); setSelected({ type: "node", id: n.id }); setView({ x: 0, y: 0, k: 1 }); }}
                >
                  {n.label}
                </button>
              ))}
          </div>
        </div>
      </aside>
    </div>
  </div>;
}
